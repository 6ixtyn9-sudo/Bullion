"""Live-faithful replay and paired A/B over frozen decision-time pools.

The replay never re-implements live selection rules: it calls the same
``build_accas`` the daily runner calls, over the ``candidate_pool`` that was
frozen at the cutoff. ``--parity`` proves that by rebuilding every receipt and
diffing ticket signatures.

Honesty rules baked in:
* a receipt without a frozen pool is skipped (post-tip re-scoring must not
  masquerade as a live pool);
* every summary prints ``n`` settled bet-days and flags ``n < 30``;
* a paired A/B that would select identical tickets is a NO-OP and is refused;
* zero settled days is reported as zero, never as a flat equity curve.

Thorough staking mirrors Ma_Golide Satellites forecasting/replay.py:
* stake_mode flat / daily_pct / per_acca_pct / kelly / skim
* daily_pct deploys stake_frac of bank per day, split equally or by weights
* per_acca_pct stakes stake_frac per ticket capped at 0.95 bank
* kelly is fractional Kelly capped at stake_frac of bank per day
* skim profit-skim vault (Satellites behaviour)
* ODDS_BANDS, slot stats, drawdown, kelly_sweep
"""

from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .calibration import DEFAULT_BRIER_CAP_2WAY
from .tickets import (
    MAX_LEG_ODDS,
    MIN_LEG_ODDS,
    NO_BET_SCHEMA,
    ODDS_BANDS,
    PRICE_WEIGHT,
    RANKING_METRIC_BLEND,
    TICKET_SCHEMA,
    VALID_RANKING_METRICS,
    GatePolicy,
    build_accas,
    _dial_weights,
    eligible_rows,
    row_price,
)

RECEIPT_RE = re.compile(r"^auto_tickets_(\d{4}-\d{2}-\d{2})_decision\.json$")
NO_BET_RE = re.compile(r"^auto_tickets_(\d{4}-\d{2}-\d{2})_no_bet\.json$")
LOW_SAMPLE_DAYS = 30
STAKE_MODES = frozenset({"flat", "daily_pct", "per_acca_pct", "kelly", "skim"})
VALID_STAKE_MODES = STAKE_MODES
# Re-export for callers that import from replay
ODDS_BANDS_EXPORT = ODDS_BANDS


@dataclass(frozen=True)
class ReplaySpec:
    legs: Optional[int] = None
    min_legs: Optional[int] = None
    max_legs: Optional[int] = None
    limit: Optional[int] = None
    min_leg_odds: Optional[float] = None
    max_leg_odds: Optional[float] = None
    min_leg_prob: Optional[float] = None
    price_weight: Optional[float] = None
    min_combined_odds: Optional[float] = None
    max_combined_odds: Optional[float] = None
    ranking_metric: Optional[str] = None
    admit_refused: Optional[bool] = None
    max_claimed_edge: Optional[float] = None
    min_claimed_edge: Optional[float] = None
    edge_flag_threshold: Optional[float] = None
    forbid_alt_line_reuse: Optional[bool] = None
    forbid_opposing: Optional[bool] = None  # alias for forbid_conflicting_game_sides
    #: ``False`` drops every leg that was let in past a gate because its lane was
    #: cold. ``True`` cannot add legs a receipt refused, so it is the same as None.
    allow_provisional: Optional[bool] = None
    #: ``False`` drops only the legs let in although the book out-predicts the
    #: model on their market (``worse_than_book`` moved to provisional).
    admit_trailing_book: Optional[bool] = None
    markets: Tuple[str, ...] = ()
    exclude_markets: Tuple[str, ...] = ()
    leagues: Tuple[str, ...] = ()
    allow_single_fallback: bool = True
    include_derived: bool = False
    stake_mode: str = "flat"
    stake_frac: float = 0.25
    daily_pct: Optional[float] = None  # alias for stake_frac
    kelly_frac: float = 0.25
    kelly_fraction: Optional[float] = None  # alias
    weights: Tuple[float, ...] = ()
    skim: float = 0.0
    #: Equal shares the day's money is cut into. ``None`` is the card's own limit,
    #: which is what the live allocator uses; a share nothing claims is not bet.
    slots: Optional[int] = None
    #: ``True`` puts money on tickets the sizing dial priced at zero.
    fund_refused: bool = False
    #: The runner's sibling rule: a position that could not pay for the ones beside
    #: it is not bet. ``None`` applies it to receipts written under it, ``True`` to
    #: every date, ``False`` to none.
    sibling_cover: Optional[bool] = None

    def __post_init__(self) -> None:
        # alias resolution — daily_pct overrides stake_frac if explicitly set
        eff_stake_frac = self.stake_frac
        if self.daily_pct is not None:
            eff_stake_frac = float(self.daily_pct)
        eff_kelly_frac = self.kelly_frac
        if self.kelly_fraction is not None:
            eff_kelly_frac = float(self.kelly_fraction)
        # normalise stake_mode lower
        mode = str(self.stake_mode).lower()
        if mode not in STAKE_MODES:
            raise ValueError(f"unknown stake mode {mode!r}")
        object.__setattr__(self, "stake_mode", mode)
        object.__setattr__(self, "stake_frac", float(eff_stake_frac))
        object.__setattr__(self, "daily_pct", float(eff_stake_frac))
        object.__setattr__(self, "kelly_frac", float(eff_kelly_frac))
        object.__setattr__(self, "kelly_fraction", float(eff_kelly_frac))
        # also normalise weights tuple
        if self.weights is not None:
            w = tuple(float(x) for x in self.weights)
            object.__setattr__(self, "weights", w)
        # coerce markets/leagues lower
        if self.markets:
            object.__setattr__(self, "markets", tuple(str(m).lower() for m in self.markets))
        if self.exclude_markets:
            object.__setattr__(self, "exclude_markets", tuple(str(m).lower() for m in self.exclude_markets))
        if self.leagues:
            object.__setattr__(self, "leagues", tuple(str(l).lower() for l in self.leagues))
        if self.ranking_metric is not None and self.ranking_metric not in VALID_RANKING_METRICS:
            raise ValueError(f"unknown ranking metric {self.ranking_metric!r}")
        if not 0 < self.stake_frac <= 0.95:
            # per_acca cap 0.95, but allow up to 1 for flat/daily_pct legacy
            if self.stake_mode == "flat":
                if not 0 < self.stake_frac <= 1:
                    raise ValueError("stake_frac must be in (0, 1]")
            else:
                if not 0 < self.stake_frac <= 0.95:
                    raise ValueError("stake_frac must be in (0, 0.95]")
            # fallback: allow 0.25 default covers
        if not 0 < self.kelly_frac <= 1:
            raise ValueError("kelly_frac must be in (0, 1]")
        if not 0 <= self.skim < 0.95:
            raise ValueError("skim must be in [0, 0.95)")
        if self.price_weight is not None:
            try:
                pw = max(0.0, min(1.0, float(self.price_weight)))
                object.__setattr__(self, "price_weight", pw)
            except (TypeError, ValueError):
                object.__setattr__(self, "price_weight", 0.15)
        if self.legs is not None and not 2 <= self.legs <= 6:
            raise ValueError("legs must be between 2 and 6")
        if self.min_legs is not None and not 2 <= self.min_legs <= 6:
            raise ValueError("min_legs must be between 2 and 6")
        if self.max_legs is not None and not 2 <= self.max_legs <= 6:
            raise ValueError("max_legs must be between 2 and 6")
        if self.min_legs is not None and self.max_legs is not None and self.min_legs > self.max_legs:
            raise ValueError("min_legs must be <= max_legs")
        if self.limit is not None and not 1 <= self.limit <= 100:
            raise ValueError("limit must be between 1 and 100")


@dataclass
class DayEvidence:
    date: str
    lane: str
    league: str
    decision_id: str
    frozen_at: str
    receipt: Dict[str, Any]
    candidate_pool: List[Dict[str, Any]]
    selection_policy: Dict[str, Any]
    outcomes_by_fid: Dict[str, str]

    @property
    def has_pool(self) -> bool:
        return bool(self.candidate_pool)

    @property
    def has_candidate_pool(self) -> bool:
        return bool(self.candidate_pool)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _evidence_files(target: Path) -> List[Path]:
    return [
        path
        for path in target.iterdir()
        if path.is_file() and (RECEIPT_RE.match(path.name) or NO_BET_RE.match(path.name))
    ]


def discovery_dirs(localdata: Path) -> List[Path]:
    if not localdata.exists():
        return []
    if _evidence_files(localdata):
        return [localdata]
    return [
        child
        for child in sorted(localdata.iterdir())
        if child.is_dir() and _evidence_files(child)
    ]


def _outcomes(lane_dir: Path) -> Dict[Tuple[str, str], Dict[str, str]]:
    path = lane_dir / "auto_tickets_performance.json"
    if not path.exists():
        return {}
    try:
        report = _read_json(path)
    except (OSError, json.JSONDecodeError):
        return {}
    by_key: Dict[Tuple[str, str], Dict[str, str]] = {}
    for day in report.get("history") or []:
        if not isinstance(day, dict):
            continue
        key = (str(day.get("date") or ""), str(day.get("decision_id") or ""))
        outcomes = by_key.setdefault(key, {})
        pool_outcomes = day.get("candidate_pool_outcomes")
        if isinstance(pool_outcomes, dict):
            for fid, outcome in pool_outcomes.items():
                if outcome in {"win", "loss", "push"}:
                    outcomes[str(fid)] = str(outcome)
        for position in day.get("positions") or []:
            for leg in position.get("legs") or []:
                fid = str(leg.get("forecast_id") or leg.get("pick_id") or "")
                outcome = leg.get("outcome") or leg.get("grade_status")
                if fid and outcome in {"win", "loss", "push"}:
                    outcomes[fid] = str(outcome)
    return by_key


def load_evidence(
    localdata: Path,
    *,
    lanes: Optional[Sequence[str]] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> List[DayEvidence]:
    """Load immutable receipts across lanes; skip pool-less legacy receipts."""
    allowed = {item.strip().lower() for item in (lanes or ()) if item.strip()}
    evidence: List[DayEvidence] = []
    for lane_dir in discovery_dirs(localdata):
        lane = lane_dir.name.lower()
        if allowed and lane not in allowed:
            continue
        # league filter via ReplaySpec is also supported; this is coarse lane filter
        outcomes = _outcomes(lane_dir)
        for path in sorted(_evidence_files(lane_dir)):
            match = RECEIPT_RE.match(path.name) or NO_BET_RE.match(path.name)
            if not match:
                continue
            date = match.group(1)
            if since and date < since:
                continue
            if until and date > until:
                continue
            receipt = _read_json(path)
            if not isinstance(receipt, dict):
                continue
            if receipt.get("schema_version") not in {TICKET_SCHEMA, NO_BET_SCHEMA}:
                continue
            pool = [row for row in receipt.get("candidate_pool") or [] if isinstance(row, dict)]
            if not pool:
                continue
            receipt.setdefault("accas", [])
            receipt.setdefault("singles", [])
            decision_id = str(receipt.get("decision_id") or "")
            evidence.append(
                DayEvidence(
                    date=date,
                    lane=lane,
                    league=str(receipt.get("league") or lane.upper()),
                    decision_id=decision_id,
                    frozen_at=str(receipt.get("frozen_at") or ""),
                    receipt=receipt,
                    candidate_pool=pool,
                    selection_policy=dict(receipt.get("selection_policy") or {}),
                    outcomes_by_fid=dict(outcomes.get((date, decision_id), {})),
                )
            )
    evidence.sort(key=lambda day: (day.date, day.league, day.decision_id))
    return evidence


def policy_limits(day: DayEvidence, spec: ReplaySpec) -> Dict[str, Any]:
    """Selection knobs for one frozen day: spec override, else the receipt."""
    policy = day.selection_policy
    requested_legs = int(policy.get("requested_legs") or 2)
    legacy_min_legs = spec.legs or requested_legs
    return {
        "legs": spec.legs or requested_legs,
        "min_legs": spec.min_legs
        if spec.min_legs is not None
        else (spec.legs or int(policy.get("min_legs") or legacy_min_legs)),
        "max_legs": spec.max_legs
        if spec.max_legs is not None
        else (spec.legs or int(policy.get("max_legs") or requested_legs)),
        "ranking_metric": spec.ranking_metric
        if spec.ranking_metric is not None
        else str(policy.get("ranking_metric") or RANKING_METRIC_BLEND),
        "max_claimed_edge": spec.max_claimed_edge
        if spec.max_claimed_edge is not None
        else policy.get("max_claimed_edge"),
        "min_claimed_edge": spec.min_claimed_edge
        if spec.min_claimed_edge is not None
        else policy.get("min_claimed_edge"),
        "edge_flag_threshold": spec.edge_flag_threshold
        if spec.edge_flag_threshold is not None
        else policy.get("edge_flag_threshold"),
        "forbid_alt_line_reuse": spec.forbid_alt_line_reuse
        if spec.forbid_alt_line_reuse is not None
        else bool(policy.get("forbid_alt_line_reuse", False)),
        "limit": spec.limit or int(policy.get("limit") or 3),
        "min_leg_odds": spec.min_leg_odds
        if spec.min_leg_odds is not None
        else float(policy.get("min_leg_odds") or MIN_LEG_ODDS),
        "max_leg_odds": spec.max_leg_odds
        if spec.max_leg_odds is not None
        else float(policy.get("max_leg_odds") or MAX_LEG_ODDS),
        "price_weight": spec.price_weight
        if spec.price_weight is not None
        else float(policy.get("price_weight") or PRICE_WEIGHT),
        "min_combined_odds": spec.min_combined_odds
        if spec.min_combined_odds is not None
        else policy.get("min_combined_odds"),
        "max_combined_odds": spec.max_combined_odds
        if spec.max_combined_odds is not None
        else policy.get("max_combined_odds"),
        "forbid_conflicting": bool(policy.get("forbid_conflicting_game_sides", True)) if spec.forbid_opposing is None else bool(spec.forbid_opposing),
        "require_disjoint_games": bool(policy.get("require_disjoint_games", False)),
    }


def trails_book(row: Dict[str, Any]) -> bool:
    """True when a leg was admitted although the book out-predicts the model on it."""
    return "worse_than_book" in ((row.get("eligibility") or {}).get("provisional_reasons") or [])


def _filter_pool(pool: Sequence[Dict[str, Any]], spec: ReplaySpec) -> List[Dict[str, Any]]:
    if not spec.markets and not spec.exclude_markets and not spec.leagues and spec.min_leg_prob is None and not spec.include_derived and spec.allow_provisional is not False and spec.admit_trailing_book is not False:
        return list(pool)
    out: List[Dict[str, Any]] = []
    for row in pool:
        market = str(row.get("market") or "").lower()
        league = str(row.get("league") or "").lower()
        if spec.leagues and league and league not in spec.leagues:
            continue
        if spec.markets and market not in spec.markets:
            continue
        if spec.exclude_markets and market in spec.exclude_markets:
            continue
        if spec.min_leg_prob is not None:
            p = row.get("calibrated_probability")
            if p is None:
                p = row.get("raw_probability")
            if p is None or float(p) < float(spec.min_leg_prob):
                continue
        if spec.allow_provisional is False and (row.get("eligibility") or {}).get("provisional_reasons"):
            continue
        if spec.admit_trailing_book is False and trails_book(row):
            continue
        # derived rows disabled by default — Bullion does not mint derived spread rows,
        # but Satellites does; keep parity: when include_derived is False, drop them.
        if not spec.include_derived and row.get("derived"):
            continue
        out.append(row)
    return out


ZERO_STAKE_CARD_DROPPED_FROM = 9
"""First receipt schema written by a runner that refuses an all-zero card.

Commit e49cca1 (2026-12-15) added the refusal and bumped the receipt schema
from 8 to 9 in the same change, so the stamp on a receipt says which rule
produced it. Before that, a card where the dial sized every position at zero was
published -- nhl 2026-12-14 holds one position at 0.000000 units -- and the
rebuild has to keep it.
"""


def _published_positions(
    day: DayEvidence, positions: List[Dict[str, Any]], *, fund_refused: bool = False
) -> List[Dict[str, Any]]:
    """Return the positions the runner would actually have published.

    The runner's test is the whole card, not each position: if every position on
    it weighs zero it publishes nothing, stamps the receipt
    ``no_position_may_carry_a_stake`` and leaves the per-row stake reason on the
    pool (``runner.run_lane``). Most zeros are not vetoes -- ``no_edge_after_record``,
    ``refused_before_sizing`` and ``trails_closing_line`` all size a leg at zero
    with ``admission_stake_vetoed_by`` left ``None`` -- so a per-position veto
    test cannot see them. That was the first shape of this fix: it read the veto
    field, missed the dialled-to-zero card, and left 2026-12-16 cfb rebuilding
    three singles against an empty receipt.

    ``_dial_weights`` is the same authority the runner uses, so "the card can
    carry no money" is decided once. ``None`` from it means the legs predate the
    field and no card was ever dialled -- no opinion, not no stake -- and those
    positions stay.
    """
    if not positions:
        return positions
    if fund_refused:
        return positions
    weights = _dial_weights(positions)
    if weights is None or any(weight > 0 for weight in weights):
        return positions
    schema = int(day.receipt.get("receipt_schema_version") or 0)
    return [] if schema >= ZERO_STAKE_CARD_DROPPED_FROM else positions


def select_tickets(day: DayEvidence, spec: ReplaySpec = ReplaySpec()) -> List[Dict[str, Any]]:
    # league filter at evidence level: if spec.leagues defined and this day's league not in it, skip
    if spec.leagues and str(day.league).lower() not in spec.leagues:
        return []
    limits = policy_limits(day, spec)
    pool = _filter_pool(day.candidate_pool, spec)
    rows = eligible_rows(
        pool,
        policy=GatePolicy(
            admit_refused=bool(spec.admit_refused),
            min_leg_odds=limits["min_leg_odds"],
            max_leg_odds=limits["max_leg_odds"],
            brier_cap_2way=DEFAULT_BRIER_CAP_2WAY,
            max_claimed_edge=limits["max_claimed_edge"],
            min_claimed_edge=limits["min_claimed_edge"],
            edge_flag_threshold=limits["edge_flag_threshold"],
        ),
    )
    if len(rows) < limits["min_legs"]:
        # singles fallback only when distinct fixtures insufficient — thin card (e.g. all rows same game)
        # not when price band simply rejects the acca; mirrors runner day-one thin-card logic
        if spec.allow_single_fallback and rows:
            distinct = len({str(r.get("game_id")) for r in rows})
            if distinct < int(limits["min_legs"]):
                def _rank(row):
                    try:
                        imp = 1.0 / float(row.get("book", {}).get("selected_decimal_price") or 999)
                    except Exception:
                        imp = 999
                    return float(row.get("calibrated_probability") or 0) - imp
                ranked = sorted(rows, key=_rank, reverse=True)
                singles = []
                for idx, row in enumerate(ranked[: min(3, int(limits["limit"]))]):
                    price = float(row.get("book", {}).get("selected_decimal_price") or 0)
                    prob = float(row.get("calibrated_probability") or 0)
                    prov = bool((row.get("eligibility") or {}).get("provisional_sample_gate_bypassed"))
                    singles.append({
                        "acca_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                        "ticket_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                        "leg_count": 1,
                        "legs": [row],
                        "combined_decimal_odds": price,
                        "estimated_joint_win_probability": prob,
                        "provisional_sample_gate_bypassed": prov,
                    })
                return _published_positions(day, singles, fund_refused=spec.fund_refused)
        return []
    tickets = build_accas(
        rows,
        min_legs=limits["min_legs"],
        max_legs=limits["max_legs"],
        limit=limits["limit"],
        price_weight=limits["price_weight"],
        ranking_metric=limits["ranking_metric"],
        min_leg_odds=limits["min_leg_odds"],
        max_leg_odds=limits["max_leg_odds"],
        min_combined_odds=limits["min_combined_odds"],
        max_combined_odds=limits["max_combined_odds"],
        forbid_conflicting_game_sides=limits["forbid_conflicting"],
        forbid_alt_line_reuse=limits["forbid_alt_line_reuse"],
        max_claimed_edge=limits["max_claimed_edge"],
        edge_flag_threshold=limits["edge_flag_threshold"],
        require_disjoint_games=limits["require_disjoint_games"],
    )
    if not tickets and spec.allow_single_fallback and rows:
        # acca builder found no disjoint pair — only fallback on thin card (distinct < min_legs)
        distinct = len({str(r.get("game_id")) for r in rows})
        if distinct < int(limits["min_legs"]):
            def _rank(row):
                try:
                    imp = 1.0 / float(row.get("book", {}).get("selected_decimal_price") or 999)
                except Exception:
                    imp = 999
                return float(row.get("calibrated_probability") or 0) - imp
            ranked = sorted(rows, key=_rank, reverse=True)
            singles = []
            for idx, row in enumerate(ranked[: min(3, int(limits["limit"]))]):
                price = float(row.get("book", {}).get("selected_decimal_price") or 0)
                prob = float(row.get("calibrated_probability") or 0)
                prov = bool((row.get("eligibility") or {}).get("provisional_sample_gate_bypassed"))
                singles.append({
                    "acca_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                    "ticket_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                    "leg_count": 1,
                    "legs": [row],
                    "combined_decimal_odds": price,
                    "estimated_joint_win_probability": prob,
                    "provisional_sample_gate_bypassed": prov,
                })
            return _published_positions(day, singles, fund_refused=spec.fund_refused)
    return _published_positions(day, tickets, fund_refused=spec.fund_refused)


def _signature(
    tickets: Sequence[Dict[str, Any]], *, with_id: bool = True
) -> List[Tuple[str, ...]]:
    signatures: List[Tuple[str, ...]] = []
    for ticket in tickets:
        legs = tuple(str(leg.get("forecast_id")) for leg in ticket.get("legs") or [])
        if with_id:
            signatures.append((str(ticket.get("acca_id") or ticket.get("ticket_id")), *legs))
        else:
            signatures.append(legs)
    return signatures


def _decimal_token(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{round(float(value), 6):.6f}"
    except (TypeError, ValueError):
        return str(value)


def _leg_price_token(leg: Dict[str, Any]) -> str:
    for candidate in (
        leg.get("decimal_odds"),
        nested_get(leg, "price_evidence", "selected_decimal_price"),
        nested_get(leg, "book", "selected_decimal_price"),
        leg.get("selected_decimal_price"),
    ):
        if candidate is not None:
            return _decimal_token(candidate)
    return ""


def nested_get(payload: Dict[str, Any], *path: str) -> Any:
    node: Any = payload
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _receipt_signature(receipt: Dict[str, Any]) -> List[Tuple[str, ...]]:
    signatures: List[Tuple[str, ...]] = []
    for collection in ("accas", "singles"):
        for position in receipt.get(collection) or []:
            if not isinstance(position, dict):
                continue
            signatures.append(
                (
                    str(position.get("ticket_id") or ""),
                    _decimal_token(position.get("combined_decimal_odds")),
                    tuple(
                        f"{leg.get('forecast_id') or leg.get('pick_id') or ''}@"
                        f"{_leg_price_token(leg)}"
                        for leg in position.get("legs") or []
                    ),
                )
            )
    return signatures


def _order_free(signatures: Sequence[Tuple[str, ...]]) -> List[Tuple[str, ...]]:
    """The same positions at the same prices, in whatever order they were presented.

    Parity's claim is that a receipt can be rebuilt, not that it was written in
    the order the rebuild happens to choose. Two conventions disagree about that
    order by design: the writer publishes money positions first (the order a
    reader sees stakes), while ``select_tickets`` re-ranks by calibrated edge.
    Ties in edge let them coincide for months; the first three-position freeze
    where they did not turned every tick red on a card that was correct
    (2026-12-20 nhl, same three positions, same prices, different order).

    A receipt is write-once and already frozen, so the comparison is what moves.
    Content is still compared exactly: a changed price, a swapped leg or a
    dropped position all survive sorting and still fail.
    """
    return sorted(signatures)


def check_parity(days: Sequence[DayEvidence]) -> Dict[str, Any]:
    checked = matched = reordered = 0
    declined: List[Dict[str, Any]] = []
    mismatches: List[Dict[str, Any]] = []
    for day in days:
        checked += 1
        rebuilt = published_card(day, ReplaySpec())
        expected = _receipt_signature(day.receipt)
        if not expected:
            # A receipt that froze nothing has no price to reproduce. Two very
            # different things look like this, and only one of them is a fault:
            #
            #   - the run declined to stake and said why ("no_position_may_carry_a_stake")
            #   - the run froze nothing and said nothing
            #
            # The first is a decision, and parity is about reproducing frozen
            # prices, not refusals -- so it is reported, not failed. The second is
            # a silent empty day and stays a mismatch. Treating both as faults is
            # what made 7 of 60 ticks red over a lane that correctly passed.
            reason = str(day.receipt.get("reason") or "").strip()
            if reason:
                declined.append({"date": day.date, "lane": day.lane, "reason": reason,
                                 "rebuild_would_have": len(rebuilt)})
                matched += 1
                continue
        actual = [
            (
                str(ticket.get("acca_id") or ticket.get("ticket_id")),
                _decimal_token(ticket.get("combined_decimal_odds")),
                tuple(
                    f"{leg.get('forecast_id')}@{_leg_price_token(leg)}"
                    for leg in ticket.get("legs") or []
                ),
            )
            for ticket in rebuilt
        ]
        if expected == actual:
            matched += 1
        elif _order_free(expected) == _order_free(actual):
            # Same card, different presentation order. Passing silently would hide
            # that the two conventions disagree, which is worth knowing every time
            # it happens; failing would call a correct card broken.
            reordered += 1
            matched += 1
        else:
            mismatches.append(
                {"date": day.date, "lane": day.lane, "expected": expected, "rebuilt": actual}
            )
    return {
        "checked": checked,
        "matched": matched,
        "reordered": reordered,
        "mismatched": len(mismatches),
        "parity": not mismatches,
        "vacuous": checked == 0,
        "mismatches": mismatches,
        "declined": declined,
    }


def _position_result(ticket: Dict[str, Any], outcomes: Dict[str, str]) -> Optional[Dict[str, Any]]:
    leg_outcomes = [
        outcomes.get(str(leg.get("forecast_id"))) for leg in ticket.get("legs") or []
    ]
    if any(outcome is None for outcome in leg_outcomes):
        return None
    if any(outcome == "loss" for outcome in leg_outcomes):
        return {"status": "loss", "profit_odds": 0.0, "effective_odds": 0.0}
    effective = 1.0
    for leg, outcome in zip(ticket.get("legs") or [], leg_outcomes):
        if outcome == "push":
            continue
        price = row_price(leg)
        if price is None:
            return None
        effective *= price
    if all(outcome == "push" for outcome in leg_outcomes):
        return {"status": "push", "profit_odds": 1.0, "effective_odds": 1.0}
    return {"status": "win", "effective_odds": effective, "profit_odds": effective}


#: First receipt schema written with the runner's sibling rule in force.
SIBLING_COVER_FROM_SCHEMA = 9


def _apply_day_coverage(day: DayEvidence, spec: ReplaySpec, tickets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Run the runner's sibling rule over a card and return what it keeps.

    The card the receipt records is not the card ``select_tickets`` builds: the
    runner drops every position whose price could not pay for the siblings it
    would share the day with before it writes. That step is part of the decision,
    not presentation, so a rebuild that wants to reproduce a receipt has to run
    it too -- otherwise the comparison is between the pre-drop card and the
    post-drop receipt.

    It is ``_enforce_stakable_coverage`` and not the bare rule, because the rule
    is judged over the positions that will carry money only: a publication the
    dial sized at zero rides the card without being held to it (nhl 2026-12-22
    froze a 2.40 acca beside two siblings at 0.000000 units). Applying the rule
    to the whole card is what dropped that publication and mismatched a day the
    runner had frozen correctly.

    ``None`` means "apply it to receipts written under it", which is what
    ``staked_tickets`` and parity both want; ``True``/``False`` override that for
    sweeps that deliberately ask the other question.
    """
    cover = spec.sibling_cover
    if cover is None:
        cover = int(day.receipt.get("receipt_schema_version") or 0) >= SIBLING_COVER_FROM_SCHEMA
    if not (cover and tickets):
        return tickets
    # Imported here: the runner owns the rule, and pulls in every provider.
    from .runner import _enforce_stakable_coverage

    accas = [t for t in tickets if len(t.get("legs") or []) > 1]
    singles = [t for t in tickets if len(t.get("legs") or []) <= 1]
    kept_accas, kept_singles, _dropped = _enforce_stakable_coverage(
        accas, singles, limit=int(policy_limits(day, spec)["limit"])
    )
    return [*kept_accas, *kept_singles]


def published_card(day: DayEvidence, spec: ReplaySpec = ReplaySpec()) -> List[Dict[str, Any]]:
    """The card a receipt would carry: selected, then sibling-covered.

    This is the rebuild ``check_parity`` compares a frozen receipt against. A
    receipt is write-once, so the card it holds is final; the rebuild has to
    reproduce the runner's decision, not just its acca builder. The difference
    is invisible on a day where the sibling rule drops nothing (every card until
    2026-12-26), and total on the days where it drops everything (those carry a
    ``reason`` and parity reports them as declined). 2026-12-26 eng.1 is the
    first day where it dropped *some* positions: three accas at 2.7798 / 3.2903
    / 3.0026, a three-position card needing 3.0 each, so 2.7798 went and the
    receipt froze two. Comparing the un-dropped card to that receipt is what
    turned every tick red from then on.
    """
    return _apply_day_coverage(day, spec, select_tickets(day, spec))


def staked_tickets(day: DayEvidence, spec: ReplaySpec) -> List[Dict[str, Any]]:
    """The day's card without the tickets that would carry no money.

    ``select_tickets`` rebuilds what was published, and a published ticket whose
    legs the dial sized at zero is not a bet. Replaying them as bets is how the
    harness came to count 114 lane tickets where 102 were staked. Legs the lane
    refused were never sized for the card, so a replay that admits them funds them.
    """
    tickets = select_tickets(day, spec)
    if not (spec.fund_refused or spec.admit_refused):
        weights = _dial_weights(tickets)
        if weights is not None:  # None: frozen before the dial existed
            tickets = [ticket for ticket, weight in zip(tickets, weights) if weight > 0]
    return _apply_day_coverage(day, spec, tickets)


def _slots(day: DayEvidence, spec: ReplaySpec, n: int) -> int:
    return max(int(spec.slots or policy_limits(day, spec)["limit"]), n)


def _allocate_stakes(
    tickets: Sequence[Dict[str, Any]],
    *,
    bank: float,
    spec: ReplaySpec,
    slots: int = 0,
) -> List[float]:
    """Stakes for one card. ``daily_pct`` is the live rule: equal shares of the day."""
    n = len(tickets)
    if n == 0 or bank <= 0:
        return [0.0] * n
    if spec.stake_mode == "flat":
        return [1.0] * n
    if spec.stake_mode == "skim":
        return [0.1] * n
    if spec.stake_mode == "daily_pct":
        budget = bank * float(spec.stake_frac)
        if spec.weights:
            raw_w = [
                float(spec.weights[i] if i < len(spec.weights) else spec.weights[-1])
                for i in range(n)
            ]
            total_w = sum(raw_w)
            if total_w > 0:
                return [budget * (w / total_w) for w in raw_w]
        return [budget / max(slots, n)] * n
    if spec.stake_mode == "per_acca_pct":
        raw = [bank * float(spec.stake_frac)] * n
        cap = bank * 0.95
        total = sum(raw)
        if total > cap and total > 0:
            scale = cap / total
            return [s * scale for s in raw]
        return raw
    # kelly — shrunk fractional Kelly capped at stake_frac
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
        fracs.append(float(spec.kelly_frac) * full_k)
    total_f = sum(fracs)
    if total_f > float(spec.stake_frac) and total_f > 0:
        scale = float(spec.stake_frac) / total_f
        fracs = [f * scale for f in fracs]
    return [bank * f for f in fracs]


def replay(
    days: Sequence[DayEvidence],
    spec: ReplaySpec = ReplaySpec(),
    *,
    starting_bank: float = 100.0,
) -> Dict[str, Any]:
    """Thorough replay — mirrors Satellites forecasting/replay.replay.

    Tracks vault/skim, peak/drawdown, slot and odds-band breakdowns, and
    flat staking baselines alongside the requested staking.
    """
    bank = float(starting_bank)
    vault = 0.0
    peak_wealth = bank
    max_dd = 0.0
    wins = losses = pushes = 0
    flat_staked = 0.0
    flat_profit = 0.0
    pending_days = 0
    settled_days = 0
    profit_total = 0.0
    daily_log_growth: List[float] = []
    tickets_rebuilt = 0
    tickets_settled = 0
    no_ticket_days = 0
    daily_records: List[Dict[str, Any]] = []
    slot_stats: Dict[int, Dict[str, Any]] = {}
    band_stats: Dict[str, Dict[str, Any]] = {
        label: {"wins": 0, "losses": 0, "pushes": 0, "staked": 0.0, "profit": 0.0}
        for label, _, _ in ODDS_BANDS
    }
    # For backward compat keys
    for day in days:
        tickets = staked_tickets(day, spec)
        if not tickets:
            no_ticket_days += 1
            continue
        tickets_rebuilt += len(tickets)
        graded = [_position_result(t, day.outcomes_by_fid) for t in tickets]
        settled = [
            (t, g)
            for t, g in zip(tickets, graded)
            if g is not None and g["status"] in {"win", "loss", "push"}
        ]
        pending_here = sum(1 for g in graded if g is None)
        if pending_here:
            pending_days += 1
        if not settled:
            continue
        # allocate stakes for settled tickets only (pending not staked)
        settled_tickets = [t for t, _ in settled]
        stakes = _allocate_stakes(settled_tickets, bank=bank, spec=spec, slots=_slots(day, spec, len(tickets)))
        day_profit = 0.0
        day_flat_pl = 0.0
        day_staked = sum(stakes)
        day_returned = 0.0
        day_ticket_ids: List[str] = []
        for idx, ((ticket, result), stake) in enumerate(zip(settled, stakes), 1):
            day_ticket_ids.append(str(ticket.get("ticket_id") or ticket.get("acca_id") or idx))
            status = result["status"]
            eff = float(result["effective_odds"]) if status == "win" else 1.0
            # thorough flat baseline per position (1u)
            if status == "win":
                wins += 1
                day_returned += stake * eff
                day_profit += stake * (eff - 1.0)
                t_flat_pl = eff - 1.0
            elif status == "loss":
                losses += 1
                t_flat_pl = -1.0
                day_profit -= stake
            else:
                pushes += 1
                day_returned += stake
                t_flat_pl = 0.0
            flat_staked += 1.0
            flat_profit += t_flat_pl
            day_flat_pl += t_flat_pl
            # slot stats (limit order)
            slot = slot_stats.setdefault(idx, {"wins": 0, "losses": 0, "pushes": 0, "staked": 0.0, "profit": 0.0})
            slot["wins" if status == "win" else "losses" if status == "loss" else "pushes"] += 1
            slot["staked"] += 1.0
            slot["profit"] += t_flat_pl
            # odds bands (flat 1u)
            comb_odds = float(ticket.get("combined_decimal_odds") or 1.0)
            for label, lo, hi in ODDS_BANDS:
                if lo <= comb_odds < hi:
                    b = band_stats[label]
                    b["wins" if status == "win" else "losses" if status == "loss" else "pushes"] += 1
                    b["staked"] += 1.0
                    b["profit"] += t_flat_pl
                    break
            tickets_settled += 1
        # vault skim on profit
        wealth_before = bank + vault
        net = day_returned - day_staked if settled else 0.0
        # day_profit already net for non-push; adjust for push stake return above
        # recompute net correctly: profit_total already day_profit
        if spec.skim > 0 and day_profit > 0:
            skimmed = day_profit * float(spec.skim)
            vault += skimmed
            bank = max(1e-9, bank + day_profit - skimmed)
        else:
            bank = max(1e-9, bank + day_profit)
        profit_total += day_profit
        wealth_after = bank + vault
        log_growth = math.log(wealth_after / wealth_before) if wealth_before > 0 and wealth_after > 0 else float("-inf")
        daily_log_growth.append(log_growth)
        settled_days += 1
        peak_wealth = max(peak_wealth, wealth_after)
        dd = (wealth_after - peak_wealth) / peak_wealth if peak_wealth else 0.0
        max_dd = min(max_dd, dd)
        daily_records.append({
            "date": day.date,
            "tickets": len(settled),
            "ticket_ids": tuple(day_ticket_ids),
            "flat_pl": day_flat_pl,
            "log_growth": log_growth,
            "bank_after": bank,
            "vault_after": vault,
            "wealth_after": wealth_after,
        })
    mean_growth = sum(daily_log_growth) / len(daily_log_growth) if daily_log_growth else None
    low_sample = settled_days < LOW_SAMPLE_DAYS
    flat_roi = (flat_profit / flat_staked) if flat_staked else None
    hit_rate = wins / (wins + losses) if (wins + losses) else None
    # backward compat keys + thorough keys
    return {
        "stake_mode": spec.stake_mode,
        "stake_frac": spec.stake_frac,
        "daily_pct": spec.daily_pct,
        "kelly_frac": spec.kelly_frac,
        "kelly_fraction": spec.kelly_fraction,
        "legs": spec.legs,
        "limit": spec.limit,
        "days_considered": len(days),
        "settled_days": settled_days,
        "pending_days": pending_days,
        "no_ticket_days": no_ticket_days,
        "tickets_rebuilt": tickets_rebuilt,
        "tickets_settled": tickets_settled,
        "profit_units": round(profit_total, 6),
        "final_bank": round(bank, 6),
        "starting_bank": starting_bank,
        "final_wealth": round(bank + vault, 6),
        "peak_wealth": round(peak_wealth, 6),
        "max_drawdown": round(max_dd, 6),
        "mean_daily_log_growth": None if mean_growth is None else round(mean_growth, 8),
        "mean_log_growth_per_day": None if mean_growth is None else round(mean_growth, 8),
        "low_sample": low_sample,
        "low_sample_flag": "[LOW SAMPLE: n < 30]" if low_sample else "sample >= 30 settled bet-days",
        "note": (
            "zero settled bet-days: no profit, edge, or readiness claim is supported"
            if settled_days == 0
            else "paper replay only; not a forecast of future returns"
        ),
        # thorough extras
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "hit_rate": hit_rate,
        "flat_staked": flat_staked,
        "flat_profit": flat_profit,
        "flat_roi": flat_roi,
        "skimmed_vault": round(vault, 6),
        "total_wealth": round(bank + vault, 6),
        "slots": slot_stats,
        "odds_bands": band_stats,
        "daily": daily_records,
    }


def dial_census(days: Sequence[DayEvidence]) -> Dict[str, Any]:
    """Grade the dial on every leg it saw, not just the ones it staked.

    The question a no-bet raises is not "what would the ticket have paid" — that
    is hindsight, and with 37 bet-days against 35 declined ones there is always
    an example either way. The estimable question is whether the legs the dial
    refused won *less often than their prices required*: a leg at 1.907 must win
    52.4% of the time to break even, and if the refused population wins 49.4% the
    refusal was right in direction regardless of any single day.

    Every pool row carries ``admission_stake``, so the split is the system's own
    decision and not a reconstruction. Rows without a settled outcome are
    dropped, never assumed. ``z`` is the standard error of the gap against
    break-even; at n near 1,200 a 2.5pp gap is suggestive, not a verdict —
    roughly 3,000 legs per arm are needed to separate it from noise.
    """
    groups: Dict[str, List[Tuple[float, bool, float]]] = {"refused": [], "staked": []}
    for day in days:
        for row in day.candidate_pool:
            eligibility = row.get("eligibility") or {}
            if "admission_stake" not in eligibility:
                continue
            outcome = day.outcomes_by_fid.get(row.get("forecast_id") or row.get("pick_id"))
            if outcome not in ("win", "loss"):
                continue
            price = row_price(row)
            if price is None or price <= 1.0:
                continue
            stake = float(eligibility.get("admission_stake") or 0.0)
            groups["staked" if stake > 0 else "refused"].append((price, outcome == "win", stake))

    def _summary(rows: List[Tuple[float, bool, float]]) -> Dict[str, Any]:
        n = len(rows)
        if not n:
            return {"n": 0}
        won = sum(1 for _, win, _ in rows if win) / n
        break_even = sum(1.0 / price for price, _, _ in rows) / n
        staked = sum(stake for _, _, stake in rows) / n
        roi = sum(((price - 1.0) if win else -1.0) for price, win, _ in rows) / n
        se = math.sqrt(max(won * (1.0 - won), 1e-9) / n)
        return {
            "n": n,
            "won": round(won, 4),
            "break_even": round(break_even, 4),
            "gap_pp": round(100.0 * (won - break_even), 2),
            "z": round((won - break_even) / se, 2) if se else None,
            "flat_roi": round(roi, 4),
            "mean_stake": round(staked, 5),
        }

    refused, staked = _summary(groups["refused"]), _summary(groups["staked"])
    # The verdict is deliberately conservative: only a gap whose interval clears
    # zero changes what the dial should do. Everything else is "keep measuring".
    verdict = "keep measuring"
    if refused.get("z") is not None and refused["z"] <= -1.96:
        verdict = "the refusals are justified"
    elif refused.get("z") is not None and refused["z"] >= 1.96:
        verdict = "the dial is refusing money"
    return {"refused": refused, "staked": staked, "verdict": verdict}


def compare_variants(
    days: Sequence[DayEvidence],
    spec_a: ReplaySpec,
    spec_b: ReplaySpec,
    *,
    iterations: int = 2000,
    seed: int = 20261126,
) -> Dict[str, Any]:
    """Paired day-block bootstrap over the daily log-growth difference."""
    diffs: List[float] = []
    identical = 0
    comparable = 0
    for day in days:
        tickets_a = staked_tickets(day, spec_a)
        tickets_b = staked_tickets(day, spec_b)
        if not tickets_a and not tickets_b:
            continue
        comparable += 1
        if _signature(tickets_a, with_id=False) == _signature(tickets_b, with_id=False):
            identical += 1
        result_a = _day_growth(tickets_a, day, spec_a)
        result_b = _day_growth(tickets_b, day, spec_b)
        # A day one arm declines to bet is a FLAT day for that arm (log growth
        # 0.0), not a day that drops out of the comparison. Skipping it excludes
        # exactly the days a filter earns its keep by sitting out — the floor's
        # single best day was one of them (cfb 2026-12-12, where only the
        # unfiltered arm bet, and lost). A day that selected tickets but has not
        # settled stays unpaired: `None` there means unknown, not flat.
        if result_a is None and not tickets_a:
            result_a = 0.0
        if result_b is None and not tickets_b:
            result_b = 0.0
        if result_a is None or result_b is None:
            continue
        diffs.append(result_a - result_b)
    if comparable and identical == comparable:
        # also check sizing same — if only sizing differs, not a no-op (Satellites logic)
        sizing_same = (
            spec_a.stake_mode == spec_b.stake_mode
            and spec_a.stake_frac == spec_b.stake_frac
            and spec_a.kelly_frac == spec_b.kelly_frac
            and spec_a.weights == spec_b.weights
            and spec_a.skim == spec_b.skim
            and spec_a.slots == spec_b.slots
        )
        if sizing_same:
            return {
                "status": "no_op",
                "reason": "variants select identical tickets on every comparable day",
                "comparable_days": comparable,
            }
    if not diffs:
        return {
            "status": "insufficient",
            "reason": "no day has settled tickets under both variants",
            "comparable_days": comparable,
        }
    boot = _bootstrap_mean(diffs, iterations=iterations, seed=seed)
    return {
        "status": "ok",
        "comparable_days": comparable,
        "settled_days": len(diffs),
        "mean_daily_log_growth_diff": boot["mean"],
        "ci95": boot["ci95"],
        "p_a_better": boot["p_positive"],
        "low_sample": len(diffs) < LOW_SAMPLE_DAYS,
        "low_sample_flag": "[LOW SAMPLE: n < 30]" if len(diffs) < LOW_SAMPLE_DAYS else "sample >= 30 settled bet-days",
        "note": "paired day-block bootstrap; identical tickets are refused before resampling",
    }


def _day_growth(
    tickets: Sequence[Dict[str, Any]], day: DayEvidence, spec: ReplaySpec
) -> Optional[float]:
    if not tickets:
        return None
    bank = 100.0
    # use thorough allocator for single day
    stakes = _allocate_stakes(tickets, bank=bank, spec=spec, slots=_slots(day, spec, len(tickets)))
    profit = 0.0
    settled = 0
    for ticket, stake in zip(tickets, stakes):
        result = _position_result(ticket, day.outcomes_by_fid)
        if result is None:
            return None
        if result["status"] == "loss":
            profit -= stake
        elif result["status"] == "win":
            profit += stake * (float(result["effective_odds"]) - 1.0)
        settled += 1
    if settled != len(tickets):
        return None
    return math.log(max((bank + profit) / bank, 1e-9))


_AUTOBET_MODULE: Any = None


def _autobet_module() -> Any:
    """Load scripts/bullion_autobet.py in place, once.

    The card lives in a script, not the package, and replaying it must run the
    card's own code rather than a copy of the recipe. Importing it by path keeps
    the harness stdlib-only and avoids the circular import (bullion_autobet
    imports load_evidence from this module). Cached because every card
    measurement — parity, opportunity cost, each rule variant — needs it.
    """
    global _AUTOBET_MODULE
    if _AUTOBET_MODULE is not None:
        return _AUTOBET_MODULE
    import importlib.util
    import sys

    root = Path(__file__).resolve().parents[2]
    spec_path = root / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_replay", spec_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bullion_autobet_replay"] = mod
    spec.loader.exec_module(mod)  # type: ignore
    _AUTOBET_MODULE = mod
    return mod


def replay_autobet(
    localdata: Path,
    rule=None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
) -> Dict[str, Any]:
    """Replay Bullion Autobet (cross-league 4-freeze 25%% daily_pct) over frozen pools.

    Uses existing machinery: bullion_autobet.load_pool + walk_forward with
    PAPER_BANK_UNITS and daily_pct staking. Returns a harness-ready report with
    per-card banks, wins/losses, flat vs 25%% wealth. No new state file.
    """
    mod = _autobet_module()
    Rule = mod.Rule
    r = rule or Rule()
    pool, implausible = mod.load_pool(Path(localdata), r)
    if not pool:
        return {
            "mode": "autobet",
            "stake_mode": "daily_pct",
            "stake_frac": stake_frac,
            "starting_bank": starting_bank,
            "days_considered": 0,
            "settled_days": 0,
            "pending_days": 0,
            "no_ticket_days": 0,
            "profit_units": 0.0,
            "final_bank": round(starting_bank, 6),
            "cards": {},
            "record": [],
            "note": "no eligible Bullion frozen legs found (need auto_tickets_*_decision.json pools)",
            "low_sample": True,
            "low_sample_flag": "[LOW SAMPLE: n < 30]",
        }
    record = mod.walk_forward(pool, r, starting_bank=starting_bank, stake_frac=stake_frac)
    # Aggregate per-card like harness expects
    cards_summary: Dict[str, Any] = {}
    total_profit = 0.0
    total_settled = 0
    total_pending = 0
    total_wins = 0
    total_losses = 0
    for spec in mod.CARDS:
        every = [t for d in record for t in d["cards"][spec.key]["tickets"]]
        settled = [t for t in every if t["profit"] is not None]
        wins = sum(1 for t in settled if t["profit"] > 0)
        losses = len(settled) - wins
        pending = len(every) - len(settled)
        profit = sum(t["profit"] for t in settled) if settled else 0.0
        bank = record[-1]["banks"][spec.key] if record and "banks" in record[-1] else starting_bank + profit
        cards_summary[spec.key] = {
            "title": spec.title,
            "tickets": len(every),
            "settled": len(settled),
            "pending": pending,
            "wins": wins,
            "losses": losses,
            "profit_units": round(profit, 6),
            "final_bank": round(bank, 6),
        }
        total_profit += profit
        total_settled += len(settled)
        total_pending += pending
        total_wins += wins
        total_losses += losses
    settled_days = sum(1 for d in record if any(t["profit"] is not None for spec in mod.CARDS for t in d["cards"][spec.key]["tickets"]))
    pending_days = sum(1 for d in record if any(t["profit"] is None for spec in mod.CARDS for t in d["cards"][spec.key]["tickets"]))
    # overall bank is per-card? For report use MODEL as primary, but also sum
    final_bank = cards_summary.get("model", {}).get("final_bank", starting_bank)
    return {
        "mode": "autobet",
        "stake_mode": "daily_pct",
        "stake_frac": stake_frac,
        "starting_bank": starting_bank,
        "days_considered": len(record),
        "settled_days": settled_days,
        "pending_days": pending_days,
        "no_ticket_days": sum(1 for d in record if all(len(d["cards"][s.key]["tickets"])==0 for s in mod.CARDS)),
        "profit_units": round(total_profit, 6),
        "final_bank": round(final_bank, 6),
        "cards": cards_summary,
        "record": record,
        "implausible_filtered": implausible,
        "low_sample": total_settled < 30,
        "low_sample_flag": "[LOW SAMPLE: n < 30]" if total_settled < 30 else "sample >= 30 settled bet-days",
        "note": "paper replay only; not a forecast of future returns",
        "wins": total_wins,
        "losses": total_losses,
    }


#: (date, profit, stake, settled, pending, won, lost, flat profit) for one card-day.
CardDay = Tuple[str, float, float, int, int, int, int, float]


def ticket_flat_profit(ticket: Dict[str, Any]) -> float:
    """A settled ticket's result per 1u staked on it."""
    stake = float(ticket.get("stake") or 0.0)
    return float(ticket.get("profit") or 0.0) / stake if stake else 0.0


def _card_day_series(record: Sequence[Dict[str, Any]], key: str) -> List[CardDay]:
    """One row per date for one card.

    ``profit`` is in the card's own staked units, which is what the published bank
    is denominated in. Flat profit is summed ticket by ticket here because it
    cannot be recovered later: a day's profit over its stake is that day's average
    return, and tickets in one day carry different stakes.
    """
    out: List[CardDay] = []
    for row in record:
        tickets: List[Dict[str, Any]] = []
        if key == "all":
            for card in (row.get("cards") or {}).values():
                tickets.extend(card.get("tickets") or [])
        else:
            tickets = list((row.get("cards") or {}).get(key, {}).get("tickets") or [])
        settled = [t for t in tickets if t.get("profit") is not None]
        stake = sum(float(t.get("stake") or 0.0) for t in settled)
        profit = sum(float(t.get("profit") or 0.0) for t in settled)
        won = sum(1 for t in settled if float(t.get("profit") or 0.0) > 0.0)
        out.append(
            (
                str(row.get("date")),
                profit,
                stake,
                len(settled),
                len(tickets) - len(settled),
                won,
                len(settled) - won,
                sum(ticket_flat_profit(t) for t in settled),
            )
        )
    return out


def _card_summary(
    series: Sequence[CardDay],
    *,
    starting_bank: float,
) -> Dict[str, Any]:
    """The same shape the lane replay reports, so the card can sit beside lanes."""
    bets = [row for row in series if row[3]]
    if not bets:
        return {
            "bet_days": 0,
            "tickets": sum(row[4] for row in series),
            "settled": 0,
            "wins": 0,
            "losses": 0,
            "pending": sum(row[4] for row in series),
            "flat_staked": 0.0,
            "flat_profit": 0.0,
            "flat_roi": None,
            "mean_log_growth_per_day": None,
            "max_drawdown": None,
            "low_sample": True,
            "low_sample_flag": "[LOW SAMPLE: n < 30]",
        }
    bank = float(starting_bank)
    peak = bank
    max_dd = 0.0
    growths: List[float] = []
    flat_profit = 0.0
    flat_staked = 0.0
    for _date, profit, _stake, n, _pending, _won, _lost, flat in bets:
        growths.append(math.log(max((bank + profit) / bank, 1e-9)))
        bank += profit
        peak = max(peak, bank)
        if peak > 0:
            max_dd = min(max_dd, bank / peak - 1.0)
        flat_staked += float(n)
        # Used to add profit / stake for the whole day, i.e. one day's average, and
        # then divide by tickets: a sum of 13 averages over 80 tickets.
        flat_profit += flat
    mean_growth = sum(growths) / len(growths)
    return {
        "bet_days": len(bets),
        # tickets counts every ticket the card issued, open ones included, so it
        # can be checked against the card print (62 = 56 settled + 6 open).
        "tickets": sum(row[3] for row in series) + sum(row[4] for row in series),
        "settled": sum(row[3] for row in series),
        "wins": sum(row[5] for row in bets),
        "losses": sum(row[6] for row in bets),
        "pending": sum(row[4] for row in series),
        "flat_staked": round(flat_staked, 6),
        "flat_profit": round(flat_profit, 6),
        "flat_roi": round(flat_profit / flat_staked, 6) if flat_staked else None,
        "mean_log_growth_per_day": round(mean_growth, 8),
        "max_drawdown": round(max_dd, 6),
        "final_bank": round(bank, 6),
        "low_sample": len(bets) < LOW_SAMPLE_DAYS,
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]" if len(bets) < LOW_SAMPLE_DAYS else "sample >= 30 settled bet-days"
        ),
    }


def card_report(
    localdata: Path,
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
) -> Dict[str, Any]:
    """Measure the Bullion card with the instrument the lanes are measured by.

    The card was the one betting surface outside the harness: ``--parity`` and
    ``--dial`` replay lane receipts, and nothing read the composed card, so its
    record could only be quoted, never checked. This composes it with the
    autobet's OWN code path (``load_pool`` + ``walk_forward``) — a second
    implementation of the card here would mean the harness grading a copy of
    the recipe rather than the recipe — and then applies the lane metrics:
    bet-days, flat ROI at one unit per ticket, mean log growth per bet-day on
    the card's own staking, drawdown, and drop-one-day concentration.

    Reproduces the published card exactly as of 2026-12-19: MODEL 62 tickets,
    17W-39L, 6 pending, bank 104.652; BANKER 10 tickets, 5W-5L, bank 104.010.
    """
    base = replay_autobet(
        Path(localdata), rule, starting_bank=starting_bank, stake_frac=stake_frac
    )
    record = base.get("record") or []
    cards: Dict[str, Any] = {}
    for key in ("edge", "model", "banker", "all"):
        if key != "all" and key not in (base.get("cards") or {}):
            continue
        series = _card_day_series(record, key)
        summary = _card_summary(series, starting_bank=starting_bank)
        if record:
            loo = []
            for date, _p, _s, n, _pending, _won, _lost, _flat in series:
                if not n:
                    continue
                without = [row for row in series if row[0] != date]
                reduced = _card_summary(without, starting_bank=starting_bank)
                loo.append(
                    {
                        "date": date,
                        "flat_roi": reduced["flat_roi"],
                        "mean_log_growth_per_day": reduced["mean_log_growth_per_day"],
                    }
                )
            summary["leave_one_day_out"] = loo
            summary["worst_drop"] = min(
                loo,
                key=lambda row: (
                    row["mean_log_growth_per_day"]
                    if row["mean_log_growth_per_day"] is not None
                    else 0.0
                ),
            ) if loo else None
        cards[key] = summary
    return {
        "mode": "card",
        "stake_mode": "daily_pct",
        "stake_frac": stake_frac,
        "starting_bank": starting_bank,
        "days_considered": base.get("days_considered"),
        "cards": cards,
        "note": "paper replay only; not a forecast of future returns",
        "low_sample": bool((cards.get("all") or {}).get("low_sample", True)),
        "low_sample_flag": (cards.get("all") or {}).get("low_sample_flag"),
    }


# One rule relaxed at a time, everything else held. Each is a knob the card
# actually reads, so the comparison is the recipe against itself and not the
# harness against a rewritten card.
CARD_RULE_VARIANTS: Tuple[Tuple[str, Dict[str, Any]], ...] = (
    ("league cap off (max_per_league 1->5)", {"max_per_league": 5}),
    ("more tickets (per_freeze 3->6)", {"tickets_per_freeze": 6}),
    ("odds floor off (min_leg_odds 1.30->1.00)", {"min_leg_odds": 1.00}),
    ("combined cap off (5.0->20.0)", {"max_combined": 20.0}),
    ("proven-lane legs 2->1", {"proven_lane_legs": 1}),
    ("EV bar off (min_ev 2%->0%)", {"min_ev": 0.0}),
)


def _card_daily_growth(
    series: Sequence[CardDay],
    *,
    starting_bank: float,
) -> Dict[str, Optional[float]]:
    """date -> log growth for that bet-day, or None where the day has open tickets.

    ``None`` means unknown, not flat: a day whose tickets have not settled
    cannot be paired with anything, and treating it as a zero would pull every
    comparison toward "no difference".
    """
    out: Dict[str, Optional[float]] = {}
    bank = float(starting_bank)
    for date, profit, _stake, n, pending, _won, _lost, _flat in series:
        if pending:
            out[date] = None
            continue
        if not n:
            out[date] = 0.0  # bet no ticket that day: flat by construction
            continue
        out[date] = math.log(max((bank + profit) / bank, 1e-9))
        bank += profit
    return out


def _bootstrap_mean(
    diffs: Sequence[float], *, iterations: int, seed: int
) -> Dict[str, Any]:
    """Day-block bootstrap over paired differences, shareable by any comparison."""
    count = len(diffs)
    if not count:
        return {"mean": None, "ci95": None, "p_positive": None, "n": 0}
    rng = random.Random(seed)
    means: List[float] = []
    for _ in range(iterations):
        sample = [diffs[rng.randrange(count)] for _ in range(count)]
        means.append(sum(sample) / count)
    means.sort()
    return {
        "mean": round(sum(diffs) / count, 8),
        "ci95": [
            round(means[int(0.025 * iterations)], 8),
            round(means[int(0.975 * iterations) - 1], 8),
        ],
        "p_positive": round(sum(1 for value in means if value > 0.0) / iterations, 4),
        "n": count,
    }


def _deployment(record: Sequence[Dict[str, Any]], rule: Any, stake_frac: float) -> Dict[str, Any]:
    """How much of the card's own capacity it actually spent.

    Two different kinds of unused capacity, kept apart because only one of them
    is money: freeze slots it never filled (a ticket it could have placed) and
    budget it never staked (a stake that sat idle). Neither is a loss — an
    unplaced ticket cannot lose — but a card that uses a third of its slots is
    being measured on a thinner book than its rules imply.
    """
    tickets = 0
    slots = 0
    offered = 0.0
    staked = 0.0
    days = 0
    for row in record:
        days += 1
        n_freezes = len(row.get("freezes") or {}) or 0
        bank_before = row.get("bank_before") or {}
        for key in ("edge", "model", "banker"):
            budget = bank_before.get(key)
            if budget is None:
                continue
            offered += stake_frac * float(budget)  # the day's whole budget, per card
            for ticket in (row.get("cards") or {}).get(key, {}).get("tickets") or []:
                tickets += 1
                staked += float(ticket.get("stake") or 0.0)
            slots += n_freezes * int(getattr(rule, "tickets_per_freeze", 0) or 0)
    return {
        "days": days,
        "tickets": tickets,
        "freeze_slots": slots,
        "slot_fill": round(tickets / slots, 4) if slots else None,
        "budget_offered": round(offered, 4),
        "budget_staked": round(staked, 4),
        "budget_used": round(staked / offered, 4) if offered else None,
    }


def _leg_ledger(pool: Dict[str, List[Dict[str, Any]]], record: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Flat 1u-per-leg return of the legs the card staked against the legs it passed.

    The passed legs are what the card's own selection declined on days it was
    already allowed to bet — it is the selection opportunity cost as a number
    rather than a claim. It is not a portfolio: 1u on every passed leg is
    thousands of units at risk at once, and same-game legs are correlated. Read
    it as the drift of the pool the card is choosing from, not as money left.
    """
    staked_ids = set()
    for row in record:
        for card in (row.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                staked_ids.update(_leg_key(ticket))

    ledger: Dict[str, Dict[str, Any]] = {
        "staked": {"legs": 0, "wins": 0, "flat_staked": 0.0, "flat_profit": 0.0},
        "passed": {"legs": 0, "wins": 0, "flat_staked": 0.0, "flat_profit": 0.0},
    }
    seen = set()
    for legs in pool.values():
        for leg in legs:
            fid = str(leg.get("forecast_id") or "")
            if not fid or fid in seen:
                continue
            seen.add(fid)
            grade = leg.get("grade")
            if grade is None:
                continue
            price = float(leg.get("price") or 0.0)
            if price <= 0.0:
                continue
            bucket = ledger["staked" if fid in staked_ids else "passed"]
            bucket["legs"] += 1
            bucket["flat_staked"] += 1.0
            if grade > 0.0:
                bucket["wins"] += 1
                bucket["flat_profit"] += price - 1.0
            else:
                bucket["flat_profit"] -= 1.0
    for bucket in ledger.values():
        bucket["flat_roi"] = (
            round(bucket["flat_profit"] / bucket["flat_staked"], 6)
            if bucket["flat_staked"]
            else None
        )
        bucket["hit_rate"] = (
            round(bucket["wins"] / bucket["legs"], 4) if bucket["legs"] else None
        )
        bucket["flat_profit"] = round(bucket["flat_profit"], 4)
        bucket["flat_staked"] = round(bucket["flat_staked"], 4)
    return ledger


def _leg_key(ticket: Dict[str, Any]) -> List[str]:
    """Stable identity for the legs on one ticket (the pool's own forecast ids)."""
    return [str(leg.get("forecast_id") or "") for leg in (ticket.get("legs") or [])]


def card_opportunity_cost(
    localdata: Path,
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
    variants: Sequence[Tuple[str, Dict[str, Any]]] = CARD_RULE_VARIANTS,
    iterations: int = 2000,
    seed: int = 20261208,
) -> Dict[str, Any]:
    """What the Bullion card's own rules cost it, and what it leaves on the table.

    "Opportunity cost" is defined here, because it is easy to assert and hard to
    measure. Three readings, all from the card's own code path:

    1. ``rule_variants`` — the card as it is against the same card with ONE rule
       relaxed, same days, same staking, same pools. Paired per-day log-growth
       difference with a day-block bootstrap. Positive means the rule is costing
       growth; negative means it is protecting growth; a CI spanning zero means
       unmeasured, which is not the same as free.
    2. ``deployment`` — freeze slots filled and budget staked against budget
       offered. Capacity the card never spent is the cost that is not a loss.
    3. ``legs`` — flat 1u-per-leg return on the legs the card staked versus the
       graded legs it passed, from the same pool.

    Nothing here is a forecast: every number is what the frozen pools say the
    card did, with n attached.
    """
    mod = _autobet_module()
    base_rule = rule or mod.Rule()
    baseline = replay_autobet(
        Path(localdata), base_rule, starting_bank=starting_bank, stake_frac=stake_frac
    )
    base_record = baseline.get("record") or []
    base_series = _card_day_series(base_record, "all")
    base_growth = _card_daily_growth(base_series, starting_bank=starting_bank)
    baseline_summary = _card_summary(base_series, starting_bank=starting_bank)

    rows: List[Dict[str, Any]] = []
    for label, overrides in variants:
        variant_rule = type(base_rule)(**{**vars(base_rule), **overrides})
        variant = replay_autobet(
            Path(localdata), variant_rule, starting_bank=starting_bank, stake_frac=stake_frac
        )
        variant_series = _card_day_series(variant.get("record") or [], "all")
        variant_summary = _card_summary(variant_series, starting_bank=starting_bank)
        variant_growth = _card_daily_growth(variant_series, starting_bank=starting_bank)
        diffs = [
            variant_growth[date] - base_growth[date]
            for date in sorted(set(base_growth) & set(variant_growth))
            if base_growth[date] is not None and variant_growth[date] is not None
        ]
        stats = _bootstrap_mean(diffs, iterations=iterations, seed=seed)
        if stats["n"] == 0:
            verdict = "no settled day in common"
        elif not any(abs(diff) > 1e-12 for diff in diffs):
            verdict = "no-op: the relaxed rule keeps the same book"
        elif stats["ci95"] is None or stats["ci95"][0] <= 0.0 <= stats["ci95"][1]:
            verdict = "not distinguishable from zero at this n"
        elif stats["mean"] > 0.0:
            verdict = "costs growth"
        else:
            verdict = "protects growth"
        rows.append(
            {
                "rule_change": label,
                "overrides": dict(overrides),
                "tickets": variant_summary["tickets"],
                "settled": variant_summary["settled"],
                "wins": variant_summary["wins"],
                "losses": variant_summary["losses"],
                "flat_roi": variant_summary["flat_roi"],
                "final_bank": variant_summary["final_bank"],
                "delta_tickets": variant_summary["tickets"] - baseline_summary["tickets"],
                "delta_flat_roi": (
                    None
                    if variant_summary["flat_roi"] is None or baseline_summary["flat_roi"] is None
                    else round(variant_summary["flat_roi"] - baseline_summary["flat_roi"], 6)
                ),
                "mean_daily_log_growth_diff": stats["mean"],
                "ci95": stats["ci95"],
                # a bootstrap over all-zero differences says nothing about which
                # arm is better, so do not report a p for it
                "p_variant_better": (
                    None if not any(abs(diff) > 1e-12 for diff in diffs) else stats["p_positive"]
                ),
                "paired_days": stats["n"],
                "verdict": verdict,
            }
        )

    pool, _implausible = mod.load_pool(Path(localdata), base_rule)
    ledger = _leg_ledger(pool, base_record)
    paired = max((row["paired_days"] or 0) for row in rows) if rows else 0
    return {
        "mode": "card_oppcost",
        "stake_mode": "daily_pct",
        "stake_frac": stake_frac,
        "starting_bank": starting_bank,
        "baseline": baseline_summary,
        "rule_variants": rows,
        "deployment": _deployment(base_record, base_rule, stake_frac),
        "legs": ledger,
        "paired_days": paired,
        "low_sample": paired < LOW_SAMPLE_DAYS,
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]" if paired < LOW_SAMPLE_DAYS else "sample >= 30 paired bet-days"
        ),
        "note": (
            "paper replay of frozen pools; rule variants relax one knob at a time; "
            "an unmeasured cost is not a zero cost"
        ),
    }


def _day_bucket(
    record: Sequence[Dict[str, Any]], leagues: frozenset
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split settled bet-days by whether any ticket carried a leg from ``leagues``."""
    with_group: List[Dict[str, Any]] = []
    without_group: List[Dict[str, Any]] = []
    for row in record:
        tickets = [t for card in (row.get("cards") or {}).values() for t in card.get("tickets") or []]
        settled = [t for t in tickets if t.get("profit") is not None]
        if not settled:
            continue  # an open day is unknown, and an empty day is not evidence
        carrying = [t for t in settled if any(_leg_league(leg) in leagues for leg in t.get("legs") or [])]
        profit = sum(float(t.get("profit") or 0.0) for t in settled)
        stake = sum(float(t.get("stake") or 0.0) for t in settled)
        entry = {
            "date": str(row.get("date")),
            "tickets": len(settled),
            "tickets_carrying": len(carrying),
            "wins": sum(1 for t in settled if float(t.get("profit") or 0.0) > 0.0),
            "losses": sum(1 for t in settled if float(t.get("profit") or 0.0) <= 0.0),
            "profit": round(profit, 4),
            "stake": round(stake, 4),
            "roi": round(profit / stake, 6) if stake else None,
            "carrying_profit": round(sum(float(t.get("profit") or 0.0) for t in carrying), 4),
        }
        (with_group if carrying else without_group).append(entry)
    return with_group, without_group


def _leg_league(leg: Dict[str, Any]) -> str:
    return str(leg.get("league") or "").lower()


def _bucket_summary(days: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    tickets = sum(day["tickets"] for day in days)
    profit = sum(day["profit"] for day in days)
    stake = sum(day["stake"] for day in days)
    daily = [day["roi"] for day in days if day["roi"] is not None]
    return {
        "days": len(days),
        "tickets": tickets,
        "wins": sum(day["wins"] for day in days),
        "losses": sum(day["losses"] for day in days),
        "profit": round(profit, 4),
        "stake": round(stake, 4),
        "roi": round(profit / stake, 6) if stake else None,
        "mean_daily_roi": round(sum(daily) / len(daily), 6) if daily else None,
        "best_day": max(days, key=lambda day: day["profit"])["date"] if days else None,
        "worst_day": min(days, key=lambda day: day["profit"])["date"] if days else None,
    }


def card_league_split(
    localdata: Path,
    leagues: Sequence[str] = (),
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
) -> Dict[str, Any]:
    """Did the card do better on days it carried a given group of leagues?

    The desk observation is "days with soccer on the card performed better than
    days without", which is checkable and is also three days wide. This reports
    the observation at the level it was made (bet-day buckets), then separates
    the two reasons it can be true:

    * ``within_day`` — on the SAME days, tickets carrying a group leg against
      tickets that did not. Day quality cancels; composition does not.
    * ``counterfactual`` — the same card replayed with those leagues deleted
      from the frozen pool. That is the marginal value of the group, and it is
      the only one of the three that can say the group *caused* anything.

    A big bucket gap with a small counterfactual delta means the good days were
    good for the whole card, not because of the group.
    """
    group = frozenset(str(league).lower() for league in leagues)
    if not group:
        return {
            "mode": "card_split",
            "leagues": [],
            "verdict": "no league group named; nothing to split",
        }
    mod = _autobet_module()
    base_rule = rule or mod.Rule()
    baseline = replay_autobet(
        Path(localdata), base_rule, starting_bank=starting_bank, stake_frac=stake_frac
    )
    record = baseline.get("record") or []
    with_group, without_group = _day_bucket(record, group)

    # on the group days only, split by whether the ticket carried a group leg:
    # the day's conditions are held fixed, so the difference is composition
    group_dates = {day["date"] for day in with_group}
    carrying, not_carrying = [], []
    for row in record:
        if str(row.get("date")) not in group_dates:
            continue
        for card in (row.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                if ticket.get("profit") is None:
                    continue
                target = carrying if any(_leg_league(leg) in group for leg in ticket.get("legs") or []) else not_carrying
                target.append(ticket)
    within = {}
    for name, tickets in (("carrying", carrying), ("same_day_other", not_carrying)):
        stake = sum(float(t.get("stake") or 0.0) for t in tickets)
        profit = sum(float(t.get("profit") or 0.0) for t in tickets)
        within[name] = {
            "tickets": len(tickets),
            "wins": sum(1 for t in tickets if float(t.get("profit") or 0.0) > 0.0),
            "losses": sum(1 for t in tickets if float(t.get("profit") or 0.0) <= 0.0),
            "profit": round(profit, 4),
            "stake": round(stake, 4),
            "roi": round(profit / stake, 6) if stake else None,
        }

    # counterfactual: delete the group from the pool and replay the same recipe
    pool, _implausible = mod.load_pool(Path(localdata), base_rule)
    without_pool = {
        date: [leg for leg in legs if _leg_league(leg) not in group]
        for date, legs in pool.items()
    }
    counter_record = mod.walk_forward(
        without_pool, base_rule, starting_bank=starting_bank, stake_frac=stake_frac
    )
    base_profit = sum(
        float(t.get("profit") or 0.0)
        for row in record
        for card in (row.get("cards") or {}).values()
        for t in card.get("tickets") or []
        if t.get("profit") is not None
    )
    counter_profit = sum(
        float(t.get("profit") or 0.0)
        for row in counter_record
        for card in (row.get("cards") or {}).values()
        for t in card.get("tickets") or []
        if t.get("profit") is not None
    )
    per_day = []
    for row, alt in zip(record, counter_record):
        got = sum(
            float(t.get("profit") or 0.0)
            for card in (row.get("cards") or {}).values()
            for t in card.get("tickets") or []
            if t.get("profit") is not None
        )
        alt_got = sum(
            float(t.get("profit") or 0.0)
            for card in (alt.get("cards") or {}).values()
            for t in card.get("tickets") or []
            if t.get("profit") is not None
        )
        per_day.append(
            {
                "date": str(row.get("date")),
                "with_group": round(got, 4),
                "without_group": round(alt_got, 4),
                "delta": round(got - alt_got, 4),
            }
        )
    base_bank = (record[-1].get("banks") or {}) if record else {}
    counter_bank = (counter_record[-1].get("banks") or {}) if counter_record else {}
    banks = {
        key: {
            "with_group": round(float(base_bank.get(key) or starting_bank), 4),
            "without_group": round(float(counter_bank.get(key) or starting_bank), 4),
        }
        for key in ("edge", "model", "banker")
    }

    # leg ledger: staked legs from the group against every other staked leg
    in_group: List[Dict[str, Any]] = []
    others: List[Dict[str, Any]] = []
    for row in record:
        for card in (row.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                for leg in ticket.get("legs") or []:
                    if leg.get("grade") is None:
                        continue
                    (in_group if _leg_league(leg) in group else others).append(leg)
    leg_ledger = {}
    for name, legs in (("in_group", in_group), ("other", others)):
        wins = sum(1 for leg in legs if float(leg["grade"]) > 0.0)
        flat = sum(
            (float(leg["price"]) - 1.0) if float(leg["grade"]) > 0.0 else -1.0 for leg in legs
        )
        leg_ledger[name] = {
            "legs": len(legs),
            "wins": wins,
            "losses": len(legs) - wins,
            "flat_profit": round(flat, 4),
            "flat_roi": round(flat / len(legs), 6) if legs else None,
            "hit_rate": round(wins / len(legs), 4) if legs else None,
        }

    thin = min(len(with_group), len(without_group))
    return {
        "mode": "card_split",
        "leagues": sorted(group),
        "days_with": with_group,
        "days_without": without_group,
        "summary": {
            "with_group": _bucket_summary(with_group),
            "without_group": _bucket_summary(without_group),
        },
        "within_day": {"days": len(group_dates), **within},
        "counterfactual": {
            "with_group_profit": round(base_profit, 4),
            "without_group_profit": round(counter_profit, 4),
            "delta_profit": round(base_profit - counter_profit, 4),
            "banks": banks,
            "per_day": per_day,
            "settled_days": len(per_day),
        },
        "legs": leg_ledger,
        "verdict": (
            "no settled bet-day carried this group; nothing to compare"
            if not with_group
            else f"observed on {len(with_group)} day(s) against {len(without_group)} without"
        ),
        "low_sample": thin < LOW_SAMPLE_DAYS,
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]" if thin < LOW_SAMPLE_DAYS else "sample >= 30 days per arm"
        ),
        "note": (
            "a day bucket is not identification: the same days can be good for every ticket. "
            "the counterfactual is the marginal value of the group, and it is paired by day"
        ),
    }


#: What each gate could tune, so a discarded stratum comes with a knob and not
#: just a count. "Nothing" is an answer too: a stratum no rule owns is a
#: receipt defect, and naming it that way stops it being mistaken for policy.
REJECT_TUNING = {
    "refused_by_lane": "the lane's admission gate (tickets.py soft/hard split, roi_band) — nothing in the card can reach these legs",
    "below_odds_floor": "rule.min_leg_odds",
    "implausible_claim": "rule.max_claimed_ev",
    "no_price": "nothing the card owns: the receipt has no usable price",
    "no_probability": "nothing the card owns: the receipt has no probability",
    "unparseable": "nothing the card owns: a non-numeric price or probability",
    "no_market_probability": "nothing the card owns: the market cannot be devigged",
    "no_time": "nothing the card owns: the receipt has no cutoff or no kickoff",
    "ticketed": "the card's own book — this is what it staked",
    "admitted_open_passed": "compose(): ordering, max_per_league, max_combined, tickets_per_freeze",
    "admitted_never_open": "the freeze clock (rule.*_freeze_hour) or the lane's observed_utc — the leg was never available at a freeze",
}


def _leg_identity(entry: Dict[str, Any]) -> Tuple[Any, ...]:
    """One key per leg, from whichever side of the gate it came (pool or audit)."""
    fid = str(entry.get("forecast_id") or "")
    if fid:
        return (entry.get("date"), fid)
    return (
        entry.get("date"),
        _leg_league(entry),
        entry.get("market"),
        entry.get("selection"),
        entry.get("price"),
    )


def _flat_census(legs: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Graded legs at one unit each: the only comparable price when stake varies."""
    graded = [leg for leg in legs if leg.get("grade") is not None and (leg.get("price") or 0) > 0]
    wins = sum(1 for leg in graded if float(leg["grade"]) > 0.0)
    flat = sum((float(leg["price"]) - 1.0) if float(leg["grade"]) > 0.0 else -1.0 for leg in graded)
    prices = [float(leg["price"]) for leg in graded if leg.get("price")]
    return {
        "legs": len(legs),
        "graded": len(graded),
        "pending": len(legs) - len(graded),
        "wins": wins,
        "losses": len(graded) - wins,
        "flat_profit": round(flat, 4),
        "flat_roi": round(flat / len(graded), 6) if graded else None,
        "hit_rate": round(wins / len(graded), 4) if graded else None,
        "mean_price": round(sum(prices) / len(prices), 4) if prices else None,
    }


def card_rejection_ledger(
    localdata: Path,
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
    iterations: int = 2000,
    seed: int = 20261208,
) -> Dict[str, Any]:
    """Every leg the evidence contains, by the gate that stopped it.

    The card only ever sees the pool, so a leg the lane refused is invisible to
    every other measurement in this file — including the opportunity cost one.
    ``load_pool`` can now hand back one record per dropped leg (``audit=``) and
    admit a stratum back in (``admit=``), which makes two things possible:

    * a census in which the buckets add up to every leg in the evidence, with
      the flat return of each stratum and the knob that could tune it;
    * a counterfactual per admissible stratum: the same card replayed with that
      stratum allowed into the pool, paired by day.

    Admissibility is not a judgement, it is a capability: a stratum is
    admissible only if its legs carry a price and a probability, so composition
    could actually stake them. A refused leg is admissible; a leg with no price
    never can be, and is reported as a receipt defect rather than a lost bet.
    """
    mod = _autobet_module()
    base_rule = rule or mod.Rule()
    audit: List[Dict[str, Any]] = []
    pool, implausible = mod.load_pool(Path(localdata), base_rule, audit=audit)
    record = mod.walk_forward(pool, base_rule, starting_bank=starting_bank, stake_frac=stake_frac)
    base_series = _card_day_series(record, "all")
    base_growth = _card_daily_growth(base_series, starting_bank=starting_bank)
    base_summary = _card_summary(base_series, starting_bank=starting_bank)

    ticketed_ids = set()
    for row in record:
        for card in (row.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                for leg in ticket.get("legs") or []:
                    ticketed_ids.add(_leg_identity(leg))

    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for entry in audit:
        buckets.setdefault(str(entry["reason"]), []).append(entry)
    admitted: Dict[str, List[Dict[str, Any]]] = {"ticketed": [], "admitted_open_passed": [], "admitted_never_open": []}
    for legs in pool.values():
        for leg in legs:
            if _leg_identity(leg) in ticketed_ids:
                admitted["ticketed"].append(leg)
                continue
            opened = any(
                mod._frozen_before_and_tipping_after(leg, base_rule.freeze_at(freeze, leg["date"]))
                for freeze, _field in mod.FREEZES
            )
            admitted["admitted_open_passed" if opened else "admitted_never_open"].append(leg)

    seen: set = set()
    census: List[Dict[str, Any]] = []
    for name, group in list(buckets.items()) + list(admitted.items()):
        unique = []
        for entry in group:
            key = _leg_identity(entry)
            if key in seen:
                continue
            seen.add(key)
            unique.append(entry)
        cell = _flat_census(unique)
        cell.update(
            {
                "gate": name,
                "admissible": name in getattr(mod, "ADMISSIBLE_REASONS", frozenset()),
                "could_tune": REJECT_TUNING.get(name, "unnamed gate"),
            }
        )
        census.append(cell)
    census.sort(key=lambda cell: -cell["legs"])
    total_seen = len(seen)
    accounted = sum(cell["legs"] for cell in census)

    admissions: List[Dict[str, Any]] = []
    for reason in ("refused_by_lane", "below_odds_floor", "implausible_claim"):
        if not buckets.get(reason):
            continue
        allowed, _ = mod.load_pool(Path(localdata), base_rule, admit={reason})
        alt_record = mod.walk_forward(
            allowed, base_rule, starting_bank=starting_bank, stake_frac=stake_frac
        )
        alt_series = _card_day_series(alt_record, "all")
        alt_growth = _card_daily_growth(alt_series, starting_bank=starting_bank)
        alt_summary = _card_summary(alt_series, starting_bank=starting_bank)
        diffs = [
            alt_growth[date] - base_growth[date]
            for date in sorted(set(base_growth) & set(alt_growth))
            if base_growth[date] is not None and alt_growth[date] is not None
        ]
        stats = _bootstrap_mean(diffs, iterations=iterations, seed=seed)
        if not diffs:
            verdict = "no settled day in common"
        elif not any(abs(value) > 1e-12 for value in diffs):
            verdict = "no-op: admitting it changes nothing"
        elif stats["ci95"] is None or stats["ci95"][0] <= 0.0 <= stats["ci95"][1]:
            verdict = "not distinguishable from zero at this n"
        elif stats["mean"] > 0.0:
            verdict = "admitting it would have helped"
        else:
            verdict = "admitting it would have hurt — the gate earns its keep"
        admissions.append(
            {
                "stratum": reason,
                "could_tune": REJECT_TUNING.get(reason, "unnamed gate"),
                "tickets": alt_summary["tickets"],
                "settled": alt_summary["settled"],
                "wins": alt_summary["wins"],
                "losses": alt_summary["losses"],
                "flat_roi": alt_summary["flat_roi"],
                "final_bank": alt_summary["final_bank"],
                "delta_tickets": alt_summary["tickets"] - base_summary["tickets"],
                "delta_flat_roi": (
                    None
                    if alt_summary["flat_roi"] is None or base_summary["flat_roi"] is None
                    else round(alt_summary["flat_roi"] - base_summary["flat_roi"], 6)
                ),
                "mean_daily_log_growth_diff": stats["mean"],
                "ci95": stats["ci95"],
                "p_variant_better": (
                    None if not any(abs(value) > 1e-12 for value in diffs) else stats["p_positive"]
                ),
                "paired_days": stats["n"],
                "verdict": verdict,
            }
        )
    admissions.sort(key=lambda row: -(row["mean_daily_log_growth_diff"] or 0.0))
    thin = len(base_growth)
    return {
        "mode": "card_rejects",
        "leagues_seen": len(
            {
                _leg_league(entry)
                for entries in [*buckets.values(), *admitted.values()]
                for entry in entries
            }
        ),
        "census": census,
        "admissions": admissions,
        "coverage": {
            "unique_legs": total_seen,
            "accounted": accounted,
            "balanced": accounted == total_seen,
            "implausible": implausible,
        },
        "baseline": base_summary,
        "low_sample": thin < LOW_SAMPLE_DAYS,
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]" if thin < LOW_SAMPLE_DAYS else "sample >= 30 settled bet-days"
        ),
        "note": (
            "every leg in the evidence lands in exactly one bucket; admitted strata are replayed "
            "with load_pool(admit=...), so the recipe is unchanged and only the pool differs"
        ),
    }


#: Floors and ceilings the card actually reads, swept one knob at a time. The
#: production value is included in every ladder, so each row can be read as
#: "what would this knob have done differently", never as a recommendation.
FLOOR_CEILING_GRID: Tuple[Tuple[str, Tuple[Any, ...]], ...] = (
    ("min_leg_odds", (1.00, 1.20, 1.30, 1.50, 1.70)),
    ("max_combined", (2.50, 3.50, 5.00, 8.00, 12.00)),
    ("max_legs", (2, 3, 4, 5)),
    ("min_ev", (0.00, 0.02, 0.05)),
    ("max_claimed_ev", (0.05, 0.10, 0.15, 0.25)),
    ("tickets_per_freeze", (1, 2, 3, 6)),
    ("max_per_league", (1, 2, 3)),
)


def _ticket_signature(record: Sequence[Dict[str, Any]]) -> Tuple[Tuple[str, str, Tuple[str, ...]], ...]:
    """What was actually built, so a variant that builds the same book can say so."""
    out = []
    for row in record:
        for key, card in sorted((row.get("cards") or {}).items()):
            for ticket in card.get("tickets") or []:
                out.append(
                    (
                        str(row.get("date")),
                        key,
                        tuple(sorted(str(leg.get("forecast_id") or "") for leg in ticket.get("legs") or [])),
                    )
                )
    return tuple(sorted(out))


def _spread(values: Sequence[float]) -> Dict[str, Any]:
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return {"n": 0, "min": None, "median": None, "max": None, "positive": 0}
    mid = ordered[len(ordered) // 2] if len(ordered) % 2 else (
        ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]
    ) / 2.0
    return {
        "n": len(ordered),
        "min": round(ordered[0], 6),
        "median": round(mid, 6),
        "max": round(ordered[-1], 6),
        "positive": sum(1 for value in ordered if value > 0.0),
    }


def card_ranking_sweep(
    localdata: Path,
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
    permutations: int = 40,
    grid: Sequence[Tuple[str, Sequence[Any]]] = FLOOR_CEILING_GRID,
    admit: Sequence[str] = (),
) -> Dict[str, Any]:
    """Is the card's book a result, or an artefact of the order it was built in?

    Every permutation of a real pool is not enumerable — a day can put hundreds
    of legs in front of the builder, so the space is not a list you can walk.
    What is enumerable is a *distribution*: the named orderings, a ladder of
    floors and ceilings, and N seeded permutations of the whole leg list. That
    is what this measures, and it answers the question that matters — whether
    the sign and size of the result survives being built differently.

    Each candidate runs through the card's own ``walk_forward`` on a deep copy of
    the pool, so a run cannot contaminate the next. A candidate that builds the
    identical book is reported as ``identical_to_baseline`` rather than as a
    result: two orderings that agree are one piece of evidence, not two.
    """
    import copy

    mod = _autobet_module()
    base_rule = rule or mod.Rule()

    # Two knobs are read while the pool is built, not while tickets are composed:
    # a candidate that changes one of them has to be given a pool built with it,
    # or the sweep would report "not binding" for a rule that was never applied.
    # Cached per (min_leg_odds, max_claimed_ev) so the common case still loads once.
    pool_cache: Dict[Tuple[float, float, Tuple[str, ...]], Dict[str, List[Dict[str, Any]]]] = {}

    admitted = tuple(sorted(admit))

    def _pool_for(candidate: Any) -> Dict[str, List[Dict[str, Any]]]:
        key = (float(candidate.min_leg_odds), float(candidate.max_claimed_ev), admitted)
        if key not in pool_cache:
            pool_cache[key], _ = mod.load_pool(
                Path(localdata), candidate, admit=set(admitted)
            )
        return pool_cache[key]

    series_by_label: Dict[str, List[Tuple[str, float, float, int, int, int, int]]] = {}

    def _run(candidate: Any, label: str = "") -> Tuple[Dict[str, Any], Tuple]:
        record = mod.walk_forward(
            copy.deepcopy(_pool_for(candidate)),
            candidate,
            starting_bank=starting_bank,
            stake_frac=stake_frac,
        )
        series = _card_day_series(record, "all")
        series_by_label[label] = series
        summary = _card_summary(series, starting_bank=starting_bank)
        return summary, _ticket_signature(record)

    base_summary, base_signature = _run(base_rule, "card (production)")

    def _row(label: str, summary: Dict[str, Any], signature: Tuple, kind: str, knob: str, setting: Any) -> Dict[str, Any]:
        return {
            "kind": kind,
            "label": label,
            "knob": knob,
            "setting": setting,
            "tickets": summary["tickets"],
            "settled": summary["settled"],
            "wins": summary["wins"],
            "losses": summary["losses"],
            "flat_roi": summary["flat_roi"],
            "mean_log_growth_per_day": summary["mean_log_growth_per_day"],
            "max_drawdown": summary["max_drawdown"],
            "final_bank": summary["final_bank"],
            "delta_flat_roi": (
                None
                if summary["flat_roi"] is None or base_summary["flat_roi"] is None
                else round(summary["flat_roi"] - base_summary["flat_roi"], 6)
            ),
            "delta_log_growth": (
                None
                if summary["mean_log_growth_per_day"] is None
                or base_summary["mean_log_growth_per_day"] is None
                else round(
                    summary["mean_log_growth_per_day"] - base_summary["mean_log_growth_per_day"], 8
                )
            ),
            "identical_to_baseline": signature == base_signature,
            "signature": str(mod._stable_hash(repr(signature))),
        }

    rankings: List[Dict[str, Any]] = []
    for name in getattr(mod, "RANKING_NAMES", ()):
        if name == "random":
            continue
        candidate = type(base_rule)(**{**vars(base_rule), "ranking": name})
        summary, signature = _run(candidate, name)
        rankings.append(_row(name, summary, signature, "ranking", "ranking", name))

    random_rows: List[Dict[str, Any]] = []
    for seed in range(1, max(int(permutations), 0) + 1):
        candidate = type(base_rule)(
            **{**vars(base_rule), "ranking": "random", "ranking_seed": seed}
        )
        summary, signature = _run(candidate, f"random:{seed}")
        random_rows.append(
            _row(f"random:{seed}", summary, signature, "permutation", "ranking", seed)
        )

    grid_rows: List[Dict[str, Any]] = []
    knobs: List[Dict[str, Any]] = []
    for knob, settings in grid:
        cells: List[Dict[str, Any]] = []
        for setting in settings:
            candidate = type(base_rule)(**{**vars(base_rule), knob: setting})
            summary, signature = _run(candidate, f"{knob}={setting}")
            cell = _row(f"{knob}={setting}", summary, signature, "knob", knob, setting)
            cells.append(cell)
            grid_rows.append(cell)
        # Rank the production setting against the DISTINCT books this knob can
        # build. Settings that reproduce the baseline are the baseline, so they
        # are one competitor, not several, and a tie is not a rank.
        prod_growth = base_summary["mean_log_growth_per_day"]
        others = [cell for cell in cells if not cell["identical_to_baseline"]]
        better = sum(
            1
            for cell in others
            if (cell["mean_log_growth_per_day"] if cell["mean_log_growth_per_day"] is not None else -1e9)
            > (prod_growth if prod_growth is not None else -1e9)
        )
        scored = sorted(
            others,
            key=lambda cell: -(
                cell["mean_log_growth_per_day"]
                if cell["mean_log_growth_per_day"] is not None
                else -1e9
            ),
        )
        production = getattr(base_rule, knob, None)
        knobs.append(
            {
                "knob": knob,
                "production": production,
                "settings": [cell["setting"] for cell in cells],
                "cells": cells,
                "best_setting": scored[0]["setting"] if scored else production,
                "best_log_growth": scored[0]["mean_log_growth_per_day"] if scored else None,
                "production_rank": better + 1,
                "n_distinct_books": 1 + len({cell["signature"] for cell in others}),
                "n_settings": len(cells),
                "sign_positive": sum(1 for cell in cells if (cell["flat_roi"] or 0.0) > 0.0),
                # a knob every setting of which builds the same book is not a
                # knob on this pool, and its rank is a tie, not a finding
                "binding": bool(others),
                "identical_settings": [
                    cell["setting"] for cell in cells if cell["identical_to_baseline"]
                ],
            }
        )

    def _collect(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        distinct = [row for row in rows if not row["identical_to_baseline"]]
        growths = [row["mean_log_growth_per_day"] for row in distinct]
        rois = [row["flat_roi"] for row in distinct]
        return {
            "variants": len(rows),
            "distinct_books": len(distinct),
            "identical_to_baseline": len(rows) - len(distinct),
            "flat_roi": _spread(rois),
            "log_growth": _spread(growths),
            "best": max(
                distinct,
                key=lambda row: row["mean_log_growth_per_day"]
                if row["mean_log_growth_per_day"] is not None
                else -1e9,
            )["label"] if distinct else None,
            "worst": min(
                distinct,
                key=lambda row: row["mean_log_growth_per_day"]
                if row["mean_log_growth_per_day"] is not None
                else 1e9,
            )["label"] if distinct else None,
        }

    every = rankings + random_rows + grid_rows
    distinct = [row for row in every if not row["identical_to_baseline"]]

    # The best variant of 58 is what noise looks like at n=10, so the leaders are
    # put through the same drop-one-day test the card is: a variant that only
    # wins because of one day has not beaten the card, it has found the day.
    leaders: List[Dict[str, Any]] = []
    for row in sorted(
        distinct,
        key=lambda cell: -(
            cell["mean_log_growth_per_day"]
            if cell["mean_log_growth_per_day"] is not None
            else -1e9
        ),
    )[:3]:
        series = series_by_label.get(row["label"]) or []
        drops = []
        for date, _profit, _stake, n, _pending, _won, _lost, _flat in series:
            if not n:
                continue
            reduced = _card_summary(
                [entry for entry in series if entry[0] != date], starting_bank=starting_bank
            )
            drops.append(
                {
                    "date": date,
                    "flat_roi": reduced["flat_roi"],
                    "mean_log_growth_per_day": reduced["mean_log_growth_per_day"],
                }
            )
        worst = min(
            drops,
            key=lambda cell: cell["mean_log_growth_per_day"]
            if cell["mean_log_growth_per_day"] is not None
            else 0.0,
        ) if drops else None
        leaders.append(
            {
                "label": row["label"],
                "flat_roi": row["flat_roi"],
                "mean_log_growth_per_day": row["mean_log_growth_per_day"],
                "worst_drop": worst,
                "survives_loo": bool(
                    worst
                    and worst["flat_roi"] is not None
                    and worst["flat_roi"] > 0.0
                    and (worst["mean_log_growth_per_day"] or 0.0) > 0.0
                ),
            }
        )
    base_growth = base_summary["mean_log_growth_per_day"]
    better = sum(
        1
        for row in distinct
        if row["mean_log_growth_per_day"] is not None
        and base_growth is not None
        and row["mean_log_growth_per_day"] > base_growth
    )
    return {
        "mode": "card_sweep",
        "admit": list(admitted),
        "baseline": {
            "tickets": base_summary["tickets"],
            "flat_roi": base_summary["flat_roi"],
            "mean_log_growth_per_day": base_growth,
            "final_bank": base_summary["final_bank"],
        },
        "rankings": rankings,
        "permutations": {
            "requested": int(permutations),
            "rows": random_rows,
            **_collect(random_rows),
        },
        "grid": {"rows": grid_rows, "knobs": knobs},
        "totals": {
            "variants_run": len(every),
            "distinct_books": len(distinct),
            "identical_to_baseline": len(every) - len(distinct),
            "baseline_beaten_by": better,
            "baseline_rank": better + 1,
            "sign_positive": sum(1 for row in distinct if (row["flat_roi"] or 0.0) > 0.0),
        },
        "robustness": _collect(rankings),
        "leaders": leaders,
        "low_sample": base_summary["bet_days"] < LOW_SAMPLE_DAYS,
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]"
            if base_summary["bet_days"] < LOW_SAMPLE_DAYS
            else "sample >= 30 settled bet-days"
        ),
        "note": (
            "every permutation of a real pool is not enumerable; this is the named orderings, a "
            "floor/ceiling ladder and N seeded permutations, so it is a distribution and not a proof"
        ),
    }


#: The pools the card could be handed. Production is the first: the lane gate's
#: admission, untouched. The others add back the strata the card never sees, so
#: an ordering that only works because it was never shown the bad legs can be
#: caught doing it.
PERMUTATION_ARMS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("production pool", ()),
    ("+ refused by lane", ("refused_by_lane",)),
    ("+ refused and below odds floor", ("refused_by_lane", "below_odds_floor")),
)


def card_permutation_report(
    localdata: Path,
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
    permutations: int = 120,
    arms: Sequence[Tuple[str, Sequence[str]]] = PERMUTATION_ARMS,
    grid: Sequence[Tuple[str, Sequence[Any]]] = FLOOR_CEILING_GRID,
) -> Dict[str, Any]:
    """Every ordering, on every pool the card could be given, including the refused.

    The ordering sweep measured one pool: the one the lane gate built. That pool
    is a selection already — 2,640 legs were refused into it — so an ordering
    that wins there may be winning because the bad prices were never on the
    board. This runs the same orderings and the same seeded permutations against
    wider pools, and reports each ordering's result under each arm, plus the
    paired difference between arms for the same ordering.

    "Every permutation" is a distribution here, not an enumeration: N seeded
    shuffles per arm, reported with its spread and with the count of books that
    beat production, because at this n the best of N is not a finding.
    """
    rows: List[Dict[str, Any]] = []
    for label, admit in arms:
        sweep = card_ranking_sweep(
            Path(localdata),
            rule,
            starting_bank=starting_bank,
            stake_frac=stake_frac,
            permutations=permutations,
            grid=grid,
            admit=admit,
        )
        orderings = {row["label"]: row for row in sweep["rankings"]}
        best = max(
            (row for row in sweep["rankings"] if row["mean_log_growth_per_day"] is not None),
            key=lambda row: row["mean_log_growth_per_day"],
            default=None,
        )
        rows.append(
            {
                "arm": label,
                "admit": list(admit),
                "baseline": sweep["baseline"],
                "orderings": sweep["rankings"],
                "best_ordering": (best or {}).get("label"),
                "barbell": orderings.get("barbell"),
                "permutations": {
                    key: value
                    for key, value in sweep["permutations"].items()
                    if key != "rows"
                },
                "totals": sweep["totals"],
                "leaders": sweep["leaders"],
            }
        )

    # paired by ordering: the same rule against a wider pool
    comparison: List[Dict[str, Any]] = []
    if len(rows) >= 2:
        base_orderings = {row["label"]: row for row in rows[0]["orderings"]}
        for row in rows[1:]:
            for ordering in row["orderings"]:
                before = base_orderings.get(ordering["label"])
                if not before or before["mean_log_growth_per_day"] is None:
                    continue
                after = ordering["mean_log_growth_per_day"]
                comparison.append(
                    {
                        "arm": row["arm"],
                        "ordering": ordering["label"],
                        "production_log_growth": before["mean_log_growth_per_day"],
                        "arm_log_growth": after,
                        "delta_log_growth": (
                            None
                            if after is None
                            else round(after - before["mean_log_growth_per_day"], 8)
                        ),
                        "production_flat_roi": before["flat_roi"],
                        "arm_flat_roi": ordering["flat_roi"],
                        "production_tickets": before["tickets"],
                        "arm_tickets": ordering["tickets"],
                    }
                )
    comparison.sort(key=lambda cell: -(cell["delta_log_growth"] or -1e9))
    return {
        "mode": "card_permutations",
        "permutations": permutations,
        "arms": rows,
        "comparison": comparison,
        "low_sample": any((row["baseline"].get("tickets") or 0) and True for row in rows)
        and bool(rows[0]["totals"]["distinct_books"] < LOW_SAMPLE_DAYS),
        "low_sample_flag": (
            "[LOW SAMPLE: n < 30]" if rows and rows[0]["totals"]["distinct_books"] else ""
        ),
        "note": (
            "the production pool is itself a selection; an ordering is only measured once "
            "it has been shown the legs the gate refused"
        ),
    }


_FIXTURE_LINE = re.compile(r"^(?P<home>[^·]+?)\s+vs\s+(?P<away>[^·]+?)\s*·")
_FINAL_LINE = re.compile(r"FINAL\s+(?P<home>\d+)\s*-\s*(?P<away>\d+)")


def market_capability_audit(localdata: Path, *, probe_path: Optional[Path] = None) -> Dict[str, Any]:
    """What each lane can see, what the replay can measure, and what may be bet.

    Three questions that sound alike and have different answers, so they are
    measured separately from the artefacts rather than asserted:

    ``prices_in_pool``   markets that actually reached a lane's candidate pool
    ``lane_admits``      markets the lane permission grants, from the probe
    ``board_captured``   whether any prop board was swept into the probe record
    ``can_bet``          the intersection — a market that is priced *and* admitted

    The ceiling is structural, not incidental: ``lane_permission`` iterates a
    literal four-market tuple, so no fifth market can be admitted however well it
    is priced, and the scheduled probe never passes ``--prop-pages``, so no board
    is recorded by the daily run.
    """
    from collections import Counter

    from .espn import LEAGUES, lane_permission

    days = load_evidence(Path(localdata))
    legs: Dict[str, Counter] = {}
    for day in days:
        for row in day.candidate_pool:
            lane = str(row.get("league") or day.league or day.lane or "")
            if not lane:
                continue
            legs.setdefault(lane, Counter())[str(row.get("market") or "?")] += 1

    probe_file = Path(probe_path) if probe_path else Path(localdata) / "_probes" / "espn_probe_latest.json"
    report: Dict[str, Any] = {}
    captured = ""
    boards = 0
    per_lane_probe: Dict[str, Dict[str, int]] = {}
    if probe_file.exists():
        try:
            report = json.loads(probe_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = {}
        captured = str(report.get("captured_utc") or "")
        for lane_key, entry in (report.get("leagues") or {}).items():
            counts = per_lane_probe.setdefault(
                str(lane_key),
                {"records": 0, "with_ref": 0, "swept": 0, "betting_odds": 0,
                 "board_quotes": 0, "board_two_sided": 0},
            )
            for record in ((entry.get("summary") or {}).get("field_presence") or []):
                core = record.get("core_odds") or {}
                if not core:
                    continue
                counts["records"] += 1
                if core.get("market_refs"):
                    counts["with_ref"] += 1
                if core.get("betting_odds_keys"):
                    counts["betting_odds"] += 1
                boards += len(core.get("prop_board") or [])
                if core.get("prop_board"):
                    counts["swept"] += 1
            # Reduced once per lane by the probe itself, and only when it swept:
            # this is the count of labelled two-sided prices the board actually
            # offered, not a count of boards visited.
            tally = entry.get("prop_quotes") or {}
            counts["board_quotes"] = int(tally.get("quotes") or 0)
            counts["board_two_sided"] = int(tally.get("two_sided") or 0)

    rows: List[Dict[str, Any]] = []
    for lane, counts in sorted(legs.items()):
        league = LEAGUES.get(lane)
        admits: List[str] = []
        reason = "no_probe_entry"
        if league is not None and report.get("leagues", {}).get(lane):
            permission = lane_permission(report, league)
            admits = sorted(permission.ticket_markets)
            reason = "research_only: " + permission.reason if permission.research_only else "ok"
        probe_counts = per_lane_probe.get(lane) or {}
        if probe_counts.get("swept"):
            board_state = "swept"
        elif probe_counts.get("with_ref"):
            board_state = "ref_observed_not_swept"
        elif probe_counts.get("records"):
            board_state = "no_ref_observed"
        else:
            board_state = "no_probe_records"
        rows.append(
            {
                "lane": lane,
                "legs": sum(counts.values()),
                "prices_in_pool": sorted(counts),
                "lane_admits": admits,
                "can_bet": sorted(set(counts) & set(admits)),
                "permission": reason,
                # Is there even a board to parse on this lane? A lane with no ref
                # gains nothing from parser work, which is a different fact from
                # "we have not swept it yet".
                "prop_board": board_state,
                "prop_board_refs": int(probe_counts.get("with_ref") or 0),
                "core_odds_records": int(probe_counts.get("records") or 0),
                "betting_odds_records": int(probe_counts.get("betting_odds") or 0),
                "prop_board_quotes": int(probe_counts.get("board_quotes") or 0),
                "prop_board_two_sided": int(probe_counts.get("board_two_sided") or 0),
            }
        )
    pooled = sorted({market for row in rows for market in row["prices_in_pool"]})
    admittable = sorted({market for row in rows for market in row["lane_admits"]})
    return {
        "mode": "capability",
        "rows": rows,
        "totals": {
            "lanes": len(rows),
            "legs": sum(row["legs"] for row in rows),
            "prices_in_pool": pooled,
            "lane_admits": admittable,
            "board_records_captured": boards,
            "probe_captured_utc": captured,
            "lanes_with_board_ref": sum(1 for row in rows if row["prop_board_refs"]),
            "lanes_with_betting_odds": sum(1 for row in rows if row["betting_odds_records"]),
            # Labelled board quotes: prices the board names a side for. Measured,
            # never admitted while the freeze holds.
            "prop_board_quotes": sum(row["prop_board_quotes"] for row in rows),
            "prop_board_two_sided": sum(row["prop_board_two_sided"] for row in rows),
        },
        "answers": {
            "getting_all_prices": False,
            "replay_sees_new_markets": False,
            "new_markets_bettable": False,
            "why": (
                "the pool carries three markets because nothing yet prices the rest: the board is "
                "now swept every tick and its labelled rows are counted in prop_board_quotes, but "
                "coverage still counts named-book quotes only, so a board price cannot admit a "
                "market; BTTS rows on that board carry no side label and are dropped rather than "
                "guessed, and the settings freeze holds until the 2027-01-03 review"
            ),
        },
        "note": (
            "can_bet is priced AND admitted; either alone is not a bet, and a market absent from "
            "prices_in_pool cannot be measured by any replay regardless of what it is allowed to do"
        ),
    }


def lane_score_census(localdata: Path, *, soccer_only: bool = True) -> Dict[str, Any]:
    """Final scores, read off the graded cards the lanes render.

    A graded leg prints ``FINAL 2-1`` beside its market and the fixture line above
    it names the match, so the scoreline exists in the lane artefact — but the
    ``*_decision.json`` receipts carry no score field, only win/loss per priced
    market. That asymmetry is why a both-teams-to-score question could not be
    answered from the evidence: the only record of the goals was prose.

    Reading the rendered card is the honest source today (it is what a reader
    sees), and every row keeps the file it came from so a number can always be
    traced. ``soccer_only`` drops the lanes whose scores make the metric
    meaningless (a basketball score of 111-108 is not evidence about both teams
    scoring).
    """
    from .models import SOCCER_LEAGUES

    soccer = set(SOCCER_LEAGUES)
    lanes: Dict[str, Dict[str, Any]] = {}
    for path in sorted(Path(localdata).glob("*/auto_tickets_*.txt")):
        lane = path.parent.name
        if soccer_only and lane not in soccer:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        entry = lanes.setdefault(
            lane, {"files": 0, "legs_with_score": 0, "matches": {}, "sources": []}
        )
        entry["files"] += 1
        fixture: Optional[str] = None
        found = 0
        for raw in text.splitlines():
            line = raw.strip()
            match = _FIXTURE_LINE.match(line)
            if match:
                fixture = f"{match.group('home').strip()} vs {match.group('away').strip()}"
                continue
            score = _FINAL_LINE.search(line)
            if score and fixture:
                entry["legs_with_score"] += 1
                found += 1
                entry["matches"][fixture] = (
                    int(score.group("home")),
                    int(score.group("away")),
                )
        if found and path.name not in entry["sources"]:
            entry["sources"].append(path.name)

    rows: List[Dict[str, Any]] = []
    for lane, entry in sorted(lanes.items()):
        scores = list(entry["matches"].values())
        n = len(scores)
        both = sum(1 for home, away in scores if home > 0 and away > 0)
        rows.append(
            {
                "lane": lane,
                "files": entry["files"],
                "legs_with_score": entry["legs_with_score"],
                "matches": n,
                "btts": both,
                "btts_rate": None if not n else round(both / n, 4),
                "mean_goals": None
                if not n
                else round(sum(home + away for home, away in scores) / n, 3),
                "sources": entry["sources"][:4],
            }
        )
    total_matches = sum(row["matches"] for row in rows)
    total_btts = sum(row["btts"] for row in rows)
    return {
        "mode": "lane_scores",
        "rows": rows,
        "totals": {
            "lanes": len(rows),
            "matches": total_matches,
            "btts": total_btts,
            "btts_rate": None
            if not total_matches
            else round(total_btts / total_matches, 4),
        },
        "note": (
            "scores are read from the rendered card, because the decision receipts record "
            "win/loss per priced market and no scoreline; a lane's rate covers only matches "
            "it ticketed, so it is a sample of that lane's fixtures, not a league rate"
        ),
    }


def card_freeze_sweep(
    localdata: Path,
    hours: Sequence[float] = (16.5,),
    rule: Any = None,
    *,
    starting_bank: float = 100.0,
    stake_frac: float = 0.25,
) -> Dict[str, Any]:
    """What a seventh freeze slot would do, measured against the six-freeze day.

    The gap is real: on 2026-12-19 a Serie A total was observed at 15:55 for a
    17:00 kickoff — after the 15:00 freeze, gone by the 18:00 one — so the card
    could not see a leg the lane had already priced. Opening a slot between them
    makes that leg reachable; whether it was worth reaching is a different
    question, and this reports both.

    The cost is not only the extra tickets: the day's budget is split across the
    freezes, so a seventh slot shrinks every stake on every day (25%/6 = 4.17%
    per freeze becomes 25%/7 = 3.57%). A schedule change is therefore never a
    local change, which is why it is measured rather than assumed.
    """
    import copy

    mod = _autobet_module()
    base_rule = rule or mod.Rule()
    pool_cache: Dict[Tuple[float, float], Dict[str, List[Dict[str, Any]]]] = {}

    def _pool_for(candidate: Any) -> Dict[str, List[Dict[str, Any]]]:
        key = (float(candidate.min_leg_odds), float(candidate.max_claimed_ev))
        if key not in pool_cache:
            pool_cache[key], _ = mod.load_pool(Path(localdata), candidate)
        return pool_cache[key]

    rows: List[Dict[str, Any]] = []
    for hour in (None, *hours):
        candidate = type(base_rule)(**{**vars(base_rule), "pre_evening_freeze_hour": hour})
        record = mod.walk_forward(
            copy.deepcopy(_pool_for(candidate)),
            candidate,
            starting_bank=starting_bank,
            stake_frac=stake_frac,
        )
        summary = _card_summary(_card_day_series(record, "all"), starting_bank=starting_bank)
        new_slot = [
            ticket
            for row in record
            for card in (row.get("cards") or {}).values()
            for ticket in card.get("tickets") or []
            if ticket.get("freeze") == "pre_evening"
        ]
        rows.append(
            {
                "pre_evening_hour": hour,
                "freezes": len(mod.freezes_for(candidate)),
                "budget_per_freeze": round(stake_frac / len(mod.freezes_for(candidate)), 6),
                "tickets": summary["tickets"],
                "settled": summary["settled"],
                "wins": summary["wins"],
                "losses": summary["losses"],
                "pending": summary["pending"],
                "flat_roi": summary["flat_roi"],
                "mean_log_growth_per_day": summary["mean_log_growth_per_day"],
                "final_bank": summary["final_bank"],
                "tickets_at_new_slot": len(new_slot),
                "leagues_at_new_slot": sorted(
                    {
                        str(leg.get("league"))
                        for ticket in new_slot
                        for leg in ticket.get("legs") or []
                    }
                ),
            }
        )
    baseline = rows[0]
    for row in rows[1:]:
        row["delta_tickets"] = row["tickets"] - baseline["tickets"]
        row["delta_flat_roi"] = (
            None
            if row["flat_roi"] is None or baseline["flat_roi"] is None
            else round(row["flat_roi"] - baseline["flat_roi"], 6)
        )
        row["delta_log_growth"] = (
            None
            if row["mean_log_growth_per_day"] is None
            or baseline["mean_log_growth_per_day"] is None
            else round(
                row["mean_log_growth_per_day"] - baseline["mean_log_growth_per_day"], 8
            )
        )
        row["delta_bank"] = round(row["final_bank"] - baseline["final_bank"], 3)
    return {
        "mode": "card_freezes",
        "rows": rows,
        "note": (
            "a seventh freeze shrinks every stake on every day, so the comparison is the whole "
            "schedule and not the extra slot"
        ),
    }


def lane_barbell_report(
    days: Sequence[DayEvidence],
    *,
    stake_mode: str = "daily_pct",
    stake_frac: float = 0.25,
    metric: str = "price_barbell",
    include_admitted: bool = False,
) -> Dict[str, Any]:
    """Every lane under its own ranking and under a barbell, same days, same staking.

    The card's barbell orders legs by distance from a central price, so its
    tickets are built from both ends of the board. A lane builds tickets with
    ``build_accas``, which ranks whole combinations, so the barbell there is a
    within-ticket rule: prefer the widest admissible price span, with the lane's
    own production score as tie-break. Neither definition is "the" barbell —
    they are the same idea at two levels — so this reports the bank each lane
    would hold, and lets the delta speak.

    Lanes are independent paper banks, so their banks are not comparable to one
    another by size alone: a lane that bet 9 tickets in 4 days has a bank that
    says nothing about a lane that bet 41. The column that is comparable is the
    difference within a lane, which is why the report is paired by lane.
    """
    lanes = sorted({day.lane for day in days})
    rows: List[Dict[str, Any]] = []
    base_profit: List[float] = []
    base_staked: List[float] = []
    alt_profit: List[float] = []
    alt_staked: List[float] = []
    base_growth: List[float] = []
    alt_growth: List[float] = []
    admitted_profit: List[float] = []
    admitted_staked: List[float] = []
    admitted_alt_profit: List[float] = []
    admitted_alt_staked: List[float] = []
    for lane in lanes:
        base_spec = ReplaySpec(leagues=(lane,), stake_mode=stake_mode, stake_frac=stake_frac)
        alt_spec = replace(base_spec, ranking_metric=metric)
        base = replay(days, base_spec)
        alt = replay(days, alt_spec)
        extra: Dict[str, Any] = {}
        if include_admitted:
            refused_spec = replace(base_spec, admit_refused=True)
            refused_barbell = replace(refused_spec, ranking_metric=metric)
            refused = replay(days, refused_spec)
            refused_alt = replay(days, refused_barbell)
            extra = {
                "admitted_bank": round(float(refused["final_bank"]), 3),
                "admitted_barbell_bank": round(float(refused_alt["final_bank"]), 3),
                "admitted_flat_roi": refused["flat_roi"],
                "admitted_barbell_flat_roi": refused_alt["flat_roi"],
                "admitted_tickets": refused["tickets_settled"],
                "admitted_barbell_tickets": refused_alt["tickets_settled"],
                "admitted_log_growth": refused["mean_log_growth_per_day"],
                "admitted_barbell_log_growth": refused_alt["mean_log_growth_per_day"],
            }
            admitted_profit.append(float(refused["flat_profit"]))
            admitted_staked.append(float(refused["flat_staked"]))
            admitted_alt_profit.append(float(refused_alt["flat_profit"]))
            admitted_alt_staked.append(float(refused_alt["flat_staked"]))
        base_profit.append(float(base["flat_profit"]))
        base_staked.append(float(base["flat_staked"]))
        alt_profit.append(float(alt["flat_profit"]))
        alt_staked.append(float(alt["flat_staked"]))
        base_growth.append(base["mean_log_growth_per_day"])
        alt_growth.append(alt["mean_log_growth_per_day"])
        rows.append(
            {
                "lane": lane,
                "settled_days": base["settled_days"],
                "base_bank": round(float(base["final_bank"]), 3),
                "barbell_bank": round(float(alt["final_bank"]), 3),
                "delta_bank": round(float(alt["final_bank"]) - float(base["final_bank"]), 3),
                "base_flat_roi": base["flat_roi"],
                "barbell_flat_roi": alt["flat_roi"],
                "base_tickets": base["tickets_settled"],
                "barbell_tickets": alt["tickets_settled"],
                "base_log_growth": base["mean_log_growth_per_day"],
                "barbell_log_growth": alt["mean_log_growth_per_day"],
                "base_max_dd": base["max_drawdown"],
                "barbell_max_dd": alt["max_drawdown"],
                **extra,
                "identical": (
                    base["tickets_settled"] == alt["tickets_settled"]
                    and base["flat_profit"] == alt["flat_profit"]
                    and base["final_bank"] == alt["final_bank"]
                ),
            }
        )
    base_total = sum(row["base_bank"] for row in rows if row["settled_days"])
    barbell_total = sum(row["barbell_bank"] for row in rows if row["settled_days"])
    pooled = {
        # A bank at 25% daily compounding is a path, not a rate: two arms that
        # stake the same legs in a different order hold different banks. Pooling
        # one unit per settled ticket is the stake-independent comparison.
        "base_flat_roi": round(sum(base_profit) / sum(base_staked), 6) if sum(base_staked) else None,
        "barbell_flat_roi": round(sum(alt_profit) / sum(alt_staked), 6) if sum(alt_staked) else None,
        "base_flat_staked": round(sum(base_staked), 3),
        "barbell_flat_staked": round(sum(alt_staked), 3),
        "base_mean_log_growth": round(
            sum(value for value in base_growth if value is not None) / max(len([v for v in base_growth if v is not None]), 1), 6
        ),
        "barbell_mean_log_growth": round(
            sum(value for value in alt_growth if value is not None) / max(len([v for v in alt_growth if v is not None]), 1), 6
        ),
    }
    return {
        "mode": "lane_barbell",
        "metric": metric,
        "stake_mode": stake_mode,
        "stake_frac": stake_frac,
        "lanes": rows,
        "totals": {
            "lanes": len(rows),
            "lanes_betting": sum(1 for row in rows if row["settled_days"]),
            "base_bank_total": round(base_total, 3),
            "barbell_bank_total": round(barbell_total, 3),
            "delta_bank_total": round(barbell_total - base_total, 3),
            "lanes_helped": sum(1 for row in rows if row["delta_bank"] > 0.01),
            "lanes_hurt": sum(1 for row in rows if row["delta_bank"] < -0.01),
            "lanes_identical": sum(1 for row in rows if row["identical"]),
            "pooled": pooled,
            "admitted_pooled": (
                {
                    "flat_roi": round(sum(admitted_profit) / sum(admitted_staked), 6)
                    if sum(admitted_staked)
                    else None,
                    "barbell_flat_roi": round(sum(admitted_alt_profit) / sum(admitted_alt_staked), 6)
                    if sum(admitted_alt_staked)
                    else None,
                    "flat_staked": round(sum(admitted_staked), 3),
                    "barbell_flat_staked": round(sum(admitted_alt_staked), 3),
                    "bank_total": round(sum(row["admitted_bank"] for row in rows), 3),
                    "barbell_bank_total": round(
                        sum(row["admitted_barbell_bank"] for row in rows), 3
                    ),
                }
                if include_admitted
                else None
            ),
        },
        "note": (
            "each lane is its own 100u paper bank, so banks are not comparable across lanes; "
            "the paired delta within a lane is the measurement"
        ),
    }


#: First receipt schema whose stakes are equal shares of the card's slots. Schema 4
#: split the whole day over the tickets it had; schema 8 was written under both.
EQUAL_SLOTS_FROM_SCHEMA = 9


def bank_check(localdata: Path, days: Sequence[DayEvidence]) -> Dict[str, Any]:
    """Is the harness's money the real money?

    ``check_parity`` proves the tickets and prices. This proves the other half:

    * ``settle`` — each receipt's own stakes, graded by the harness, reach the bank
      the performance ledger publishes;
    * ``rule`` — on receipts written under today's staking rule, the harness's own
      allocator at the real bank gives the receipt's stakes.

    ``today`` is a different number on purpose: the lane replayed under today's
    rule on every date, including those staked under an older one.
    """
    rows: List[Dict[str, Any]] = []
    for lane in sorted({day.lane for day in days}):
        ledger = _read_json(Path(localdata) / lane / "auto_tickets_performance.json") or {}
        real_profit = float(ledger.get("profit_units") or 0.0)
        real_n = int(ledger.get("settled_positions") or 0)
        bank = 100.0
        settled = 0
        checked = 0
        off: List[Dict[str, Any]] = []
        lane_days = sorted((day for day in days if day.lane == lane), key=lambda day: day.date)
        for day in lane_days:
            booked = {
                str(t.get("ticket_id") or t.get("acca_id")): float(t.get("stake_units") or 0.0)
                for t in [*(day.receipt.get("accas") or []), *(day.receipt.get("singles") or [])]
            }
            before = bank
            for ticket in select_tickets(day, ReplaySpec()):
                stake = booked.get(str(ticket.get("ticket_id") or ticket.get("acca_id")), 0.0)
                result = _position_result(ticket, day.outcomes_by_fid)
                if stake <= 0 or result is None:
                    continue
                settled += 1
                bank += {"win": stake * (float(result["effective_odds"]) - 1.0), "loss": -stake}.get(result["status"], 0.0)
            if int(day.receipt.get("receipt_schema_version") or 0) < EQUAL_SLOTS_FROM_SCHEMA or not booked:
                continue
            spec = ReplaySpec(stake_mode="daily_pct", stake_frac=float(day.selection_policy.get("stake_frac") or 0.25))
            tickets = staked_tickets(day, spec)
            stakes = _allocate_stakes(tickets, bank=before, spec=spec, slots=_slots(day, spec, len(tickets)))
            mine = sorted(round(s, 3) for s in stakes)
            real = sorted(round(s, 3) for s in booked.values() if s > 0)
            checked += 1
            if len(mine) != len(real) or any(abs(x - y) > 0.01 for x, y in zip(mine, real)):
                off.append({"date": day.date, "real": real, "harness": mine})
        today = replay(lane_days, ReplaySpec(stake_mode="daily_pct"))
        rows.append(
            {
                "lane": lane,
                "real_settled": real_n,
                "real_bank": round(100.0 + real_profit, 3),
                "harness_settled": settled,
                "harness_bank": round(bank, 3),
                "settle_ok": settled == real_n and abs(bank - 100.0 - real_profit) < 0.01,
                "rule_checked": checked,
                "rule_mismatches": off,
                "today_settled": today["tickets_settled"],
                "today_bank": round(today["final_bank"], 3),
                "today_max_drawdown": today["max_drawdown"],
            }
        )
    return {"mode": "bank_check", "lanes": rows, "ok": all(r["settle_ok"] and not r["rule_mismatches"] for r in rows)}


#: Smallest step above zero, so a 0 % floor refuses a leg priced at exactly zero.
_ABOVE_ZERO = 1e-9


def closing_report(localdata: Path, days: Sequence[DayEvidence]) -> Dict[str, Any]:
    """Did the market move toward our picks after we took them?

    A result is mostly luck; the closing price is a second opinion on every leg,
    won or lost, so it can tell a good setting from a lucky one on far fewer bets.
    Only legs the model prefers (EV above zero) and only prices quoted again after
    ours was taken: the rest have no movement to read.
    """
    from .clv import leg_key, market_move, read_closing
    from .placed import placed_tickets, read_log

    closing = read_closing(localdata)
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}

    def add(group: str, lane: str, date: str, leg: Dict[str, Any]) -> None:
        row = closing.get((date, *leg_key(leg["league"], leg["game_id"], leg["market"], leg["selection"], leg["line"])))
        if row is None or not row.get("close_utc") or not leg["taken_utc"] or row["close_utc"] <= leg["taken_utc"]:
            return
        move, clv = market_move(str(leg["market"]), str(leg["selection"]).lower(), leg["line"], leg["price"], row)
        if move != "unknown":
            groups.setdefault((group, lane), []).append({"move": move, "clv": clv, "game": leg["game_id"]})

    for day in days:
        bet = {str(leg.get("forecast_id")) for t in staked_tickets(day, ReplaySpec()) for leg in t["legs"]}
        for leg in day.candidate_pool:
            price = row_price(leg)
            p = leg.get("calibrated_probability")
            p = leg.get("raw_probability") if p is None else p
            if price is None or p is None or float(p) * price <= 1.0:
                continue
            if str(leg.get("forecast_id")) in bet:
                group = "bet by the lanes"
            elif (leg.get("eligibility") or {}).get("acca_eligible"):
                group = "admitted, not bet"
            else:
                group = "refused"
            book = leg.get("book") or {}
            seen = {
                "league": str(leg.get("league") or day.lane),
                "game_id": leg.get("game_id"),
                "market": leg.get("market"),
                "selection": leg.get("selection"),
                "line": leg.get("line"),
                "price": price,
                "taken_utc": book.get("observed_utc") or day.frozen_at,
            }
            add(group, "all", day.date, seen)
            add(group, day.lane, day.date, seen)
    for ticket in placed_tickets(read_log(localdata), {}):
        for leg in ticket["legs"]:
            add(f"{ticket['card'].upper()} card", "all", ticket["date"], {**leg, "game_id": leg["game"], "taken_utc": leg["cutoff"]})

    rows = []
    for (group, lane), legs in sorted(groups.items(), key=lambda kv: (kv[0][1] != "all", kv[0])):
        clvs = [leg["clv"] for leg in legs if leg["clv"] is not None]
        rows.append(
            {
                "group": group,
                "lane": lane,
                "legs": len(legs),
                "games": len({leg["game"] for leg in legs}),
                "moved_for": sum(leg["move"] == "for" for leg in legs),
                "moved_against": sum(leg["move"] == "against" for leg in legs),
                "same_line": len(clvs),
                "mean_clv": round(sum(clvs) / len(clvs), 6) if clvs else None,
            }
        )
    return {"mode": "closing", "legs_on_file": len(closing), "rows": rows}


#: Every setting ``--lane-sweep`` tries, one at a time. Fixed here so a setting
#: cannot be added because it won. A setting can only drop or re-combine legs the
#: lane admitted: what the gates refused was never on the card at any setting.
LANE_KNOBS: Tuple[Tuple[str, Dict[str, Any]], ...] = (
    ("1 ticket a day", {"limit": 1}),
    ("2 tickets a day", {"limit": 2}),
    ("2 legs only", {"legs": 2}),
    ("3 legs only", {"legs": 3}),
    ("no singles", {"allow_single_fallback": False}),
    ("leg odds from 1.40", {"min_leg_odds": 1.40}),
    ("leg odds from 1.60", {"min_leg_odds": 1.60}),
    ("leg odds from 1.80", {"min_leg_odds": 1.80}),
    ("leg odds to 2.00", {"max_leg_odds": 2.00}),
    ("leg odds to 2.50", {"max_leg_odds": 2.50}),
    ("ticket odds to 3.00", {"max_combined_odds": 3.0}),
    ("ticket odds to 4.00", {"max_combined_odds": 4.0}),
    ("ticket odds to 8.00", {"max_combined_odds": 8.0}),
    ("leg EV above 0%", {"min_claimed_edge": _ABOVE_ZERO}),
    ("leg EV above 2%", {"min_claimed_edge": 0.02 + _ABOVE_ZERO}),
    ("leg EV above 4%", {"min_claimed_edge": 0.04 + _ABOVE_ZERO}),
    ("leg EV above 6%", {"min_claimed_edge": 0.06 + _ABOVE_ZERO}),
    ("leg EV to 5%", {"max_claimed_edge": 0.05}),
    ("leg EV to 10%", {"max_claimed_edge": 0.10}),
    ("no moneyline", {"exclude_markets": ("moneyline",)}),
    ("no spread", {"exclude_markets": ("spread",)}),
    ("no total", {"exclude_markets": ("total",)}),
    ("trailing-book legs out", {"admit_trailing_book": False}),
    ("cold-start legs out", {"allow_provisional": False}),
    ("rank by price blend", {"ranking_metric": "probability_price_blend"}),
    ("rank by barbell", {"ranking_metric": "price_barbell"}),
    ("dial off", {"fund_refused": True}),
    ("sibling rule off", {"sibling_cover": False}),
    ("sibling rule on every date", {"sibling_cover": True}),
)


def _lane_arm(days: Sequence[DayEvidence], spec: ReplaySpec) -> Dict[str, Tuple[float, ...]]:
    """date -> flat result of each settled staked ticket."""
    out: Dict[str, Tuple[float, ...]] = {}
    for day in days:
        results = [_position_result(t, day.outcomes_by_fid) for t in staked_tickets(day, spec)]
        flat = tuple(
            float(r["effective_odds"]) - 1.0 if r["status"] == "win" else -1.0 if r["status"] == "loss" else 0.0
            for r in results
            if r is not None
        )
        if flat:
            out[day.date] = flat
    return out


def _flat(arm: Dict[str, Tuple[float, ...]], dates: Optional[Iterable[str]] = None) -> Tuple[int, float]:
    picked = [x for d, xs in arm.items() if dates is None or d in dates for x in xs]
    return len(picked), sum(picked)


def lane_knob_sweep(
    days: Sequence[DayEvidence],
    *,
    knobs: Sequence[Tuple[str, Dict[str, Any]]] = LANE_KNOBS,
    min_tickets: int = 5,
) -> Dict[str, Any]:
    """Which setting returned most per ticket in each lane, and whether that carries.

    Return per 1u ticket, so stake size and slots cannot win. With a few dozen
    settings on a handful of tickets something always looks good, so the second
    half asks the question the first cannot: on each day, take the setting that had
    been best in that lane on EARLIER days only, and see what it returned next.
    A setting needs ``min_tickets`` settled to be ranked at all.
    """
    rows: List[Dict[str, Any]] = []
    chosen: List[float] = []
    production: List[float] = []
    pooled: Dict[str, List[float]] = {}
    changed_days = 0
    for lane in sorted({day.lane for day in days}):
        lane_days = sorted((day for day in days if day.lane == lane), key=lambda day: day.date)
        base = _lane_arm(lane_days, ReplaySpec())
        arms = {label: _lane_arm(lane_days, ReplaySpec(**setting)) for label, setting in knobs}
        n0, u0 = _flat(base)
        for label, arm in (("as it runs today", base), *arms.items()):
            pooled.setdefault(label, []).extend(x for xs in arm.values() for x in xs)
        ranked = []
        for label, arm in arms.items():
            if arm == base:
                continue
            n, units = _flat(arm)
            if not n:
                continue
            ranked.append(
                {
                    "setting": label,
                    "settled": n,
                    "wins": sum(1 for xs in arm.values() for x in xs if x > 0),
                    "flat_profit": round(units, 4),
                    "flat_roi": round(units / n, 6),
                    "rankable": n >= min_tickets,
                }
            )
        ranked.sort(key=lambda row: (not row["rankable"], -row["flat_roi"]))
        rows.append(
            {
                "lane": lane,
                "settled": n0,
                "wins": sum(1 for xs in base.values() for x in xs if x > 0),
                "flat_profit": round(u0, 4),
                "flat_roi": round(u0 / n0, 6) if n0 else None,
                "settings": ranked,
                "no_effect": sorted(label for label, arm in arms.items() if arm == base),
            }
        )
        everything = {"as it runs today": base, **arms}
        for day in lane_days:
            before = {d.date for d in lane_days if d.date < day.date}
            scores = {}
            for label, arm in everything.items():
                n, units = _flat(arm, before)
                if n >= min_tickets:
                    scores[label] = round(units / n, 9)  # sum() rounds differently from Python 3.12 on
            if "as it runs today" not in scores:
                continue  # no record to choose from yet
            # ties go to the setting that is already live
            pick = max(scores, key=lambda label: (scores[label], label == "as it runs today"))
            got = everything[pick].get(day.date, ())
            live = base.get(day.date, ())
            chosen.extend(got)
            production.extend(live)
            changed_days += got != live

    def cell(values: Sequence[float]) -> Dict[str, Any]:
        n = len(values)
        return {
            "settled": n,
            "wins": sum(1 for x in values if x > 0),
            "flat_profit": round(sum(values), 4),
            "flat_roi": round(sum(values) / n, 6) if n else None,
        }

    return {
        "mode": "lane_knob_sweep",
        "min_tickets": min_tickets,
        "settings_tried": len(knobs),
        "lanes": rows,
        "all_lanes": {label: cell(values) for label, values in pooled.items()},
        "chosen_on_earlier_days": {**cell(chosen), "days_that_differed": changed_days},
        "production_same_days": cell(production),
        "note": "the best of many settings on a few tickets is expected to look good; the forward test is the evidence",
    }


#: Leg EV floors for ``--ev-floors``. ``None`` is the card as it is; 0.0 means
#: "strictly above zero". Fixed here so a floor cannot be re-drawn until it wins.
EV_FLOORS: Tuple[Optional[float], ...] = (None, 0.0, 0.02, 0.04, 0.06, 0.08, 0.10)


def _paired(diffs: Sequence[float]) -> Dict[str, Any]:
    if not any(abs(d) > 1e-12 for d in diffs):
        return {"mean": 0.0, "ci95": None, "p_better": None, "paired_days": len(diffs)}
    boot = _bootstrap_mean(list(diffs), iterations=2000, seed=20261223)
    return {"mean": boot["mean"], "ci95": boot["ci95"], "p_better": boot["p_positive"], "paired_days": len(diffs)}


def ev_floor_report(
    localdata: Path,
    days: Sequence[DayEvidence],
    *,
    floors: Sequence[Optional[float]] = EV_FLOORS,
    stake_frac: float = 0.25,
) -> Dict[str, Any]:
    """What each minimum leg EV would have done, to the lanes and to the cards.

    Lanes run twice: on the legs they admitted, and with the legs whose book
    out-predicts the model removed. EDGE runs under the rule in force from
    ``EDGE_OBSERVED_FROM`` applied to every date, because its committed record on
    earlier dates is a card that placed nothing. Every arm is paired by day with
    its surface as it runs today, on log growth at ``stake_frac``.
    """
    mod = _autobet_module()
    rows: List[Dict[str, Any]] = []

    def add(surface: str, floor: Optional[float], n: int, won: int, flat: float, growth: Dict[Any, Optional[float]], base: Dict[Any, Optional[float]]) -> None:
        diffs = [
            (growth.get(k, 0.0) or 0.0) - (base.get(k, 0.0) or 0.0)
            for k in sorted(set(growth) | set(base))
            if growth.get(k, 0.0) is not None and base.get(k, 0.0) is not None
        ]
        rows.append(
            {
                "surface": surface,
                "floor": floor,
                "settled": n,
                "wins": won,
                "flat_profit": round(flat, 6),
                "flat_roi": round(flat / n, 6) if n else None,
                **_paired(diffs),
            }
        )

    bases: Dict[str, Dict[Any, Optional[float]]] = {}
    for surface, trailing in (("lanes", None), ("lanes, trailing-book legs out", False)):
        for floor in floors:
            spec = ReplaySpec(
                stake_mode="daily_pct",
                stake_frac=stake_frac,
                min_claimed_edge=None if floor is None else floor + _ABOVE_ZERO,
                admit_trailing_book=trailing,
            )
            result = replay(days, spec)
            growth: Dict[Any, Optional[float]] = {}
            for day in days:
                tickets = staked_tickets(day, spec)
                if tickets:  # a lane-day neither arm bet is not a pair, as in ``--ab``
                    growth[(day.date, day.lane)] = _day_growth(tickets, day, spec)
            # Every lane arm is paired with the lanes as they are, so the second
            # block also prices removing the trailing-book legs.
            base = bases.setdefault("lanes", growth)
            add(surface, floor, result["tickets_settled"], result["wins"], result["flat_profit"], growth, base)

    pool, _ = mod.load_pool(Path(localdata), mod.Rule())
    since = min(pool) if pool else None
    for key, knob in (("edge", "min_ev"), ("model", "model_min_ev")):
        # EDGE always has a bar, so its reference arm is the bar it runs with.
        grid = floors if key == "model" else (mod.Rule.min_ev, *(f for f in floors if f not in (None, mod.Rule.min_ev)))
        for floor in grid:
            value = 0.0 if floor is None else floor + _ABOVE_ZERO
            rule = mod.Rule(**{knob: value, **({"edge_observed_from": since} if key == "edge" else {})})
            arm_pool, _ = mod.load_pool(Path(localdata), rule)
            record = mod.walk_forward(arm_pool, rule, stake_frac=stake_frac) if arm_pool else []
            series = _card_day_series(record, key)
            summary = _card_summary(series, starting_bank=100.0)
            growth = dict(_card_daily_growth(series, starting_bank=100.0))
            base = bases.setdefault(key, growth)
            add(key, floor, summary["settled"], summary["wins"], summary["flat_profit"], growth, base)
    return {
        "mode": "ev_floors",
        "stake_frac": stake_frac,
        "rows": rows,
        "note": "paper replay; the best of many floors is a lead, not a finding",
    }


def kelly_sweep(
    days: Sequence[DayEvidence],
    base_spec: ReplaySpec,
    *,
    fractions: Sequence[float] = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40),
) -> List[Dict[str, Any]]:
    """Sweep daily deployment fractions — mirrors Satellites kelly_sweep."""
    rows: List[Dict[str, Any]] = []
    for frac in fractions:
        spec = replace(base_spec, stake_mode="daily_pct", stake_frac=float(frac), daily_pct=float(frac))
        res = replay(days, spec)
        rows.append({
            "daily_pct": frac,
            "stake_frac": frac,
            "settled_days": res["settled_days"],
            "mean_log_growth_per_day": res["mean_log_growth_per_day"],
            "mean_daily_log_growth": res["mean_daily_log_growth"],
            "total_wealth": res["total_wealth"],
            "peak_wealth": res["peak_wealth"],
            "max_drawdown": res["max_drawdown"],
        })
    return rows


def merge_days(days: Sequence[DayEvidence], *, label: str = "CROSS") -> List[DayEvidence]:
    """Merge same-date lane pools into one cross-sport replay day."""
    grouped: Dict[str, List[DayEvidence]] = {}
    for day in days:
        grouped.setdefault(day.date, []).append(day)
    merged: List[DayEvidence] = []
    for date, lane_days in sorted(grouped.items()):
        pool: List[Dict[str, Any]] = []
        outcomes: Dict[str, str] = {}
        policy: Dict[str, Any] = {}
        for day in lane_days:
            pool.extend(day.candidate_pool)
            outcomes.update(day.outcomes_by_fid)
            if not policy and day.selection_policy:
                policy = dict(day.selection_policy)
        merged.append(
            DayEvidence(
                date=date,
                lane="cross",
                league=label,
                decision_id=f"cross:{date}",
                frozen_at=max(day.frozen_at for day in lane_days),
                receipt={},
                candidate_pool=pool,
                selection_policy=policy,
                outcomes_by_fid=outcomes,
            )
        )
    return merged
