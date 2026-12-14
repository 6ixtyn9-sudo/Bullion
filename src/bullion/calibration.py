"""Prequential walk-forward calibration: Platt scaling, Brier skill, honesty gates.

Only settled observations whose *result day* is strictly earlier than the
scoring day are ever visible to a report, so a forecast can never be calibrated
on its own result. Nothing here estimates a market edge from in-sample data.
"""

from __future__ import annotations

import copy
import hashlib
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

CALIBRATION_VERSION = "platt-walkforward"
DEFAULT_MIN_SAMPLES = 30
DEFAULT_BRIER_CAP_2WAY = 0.25
DEFAULT_BRIER_CAP_3WAY = 0.22
#: Fixtures with a pre-tip book price needed before the paired book Brier may
#: gate anything. Below this the comparison is noise, not evidence.
DEFAULT_MIN_BOOK_BRIER_GAMES = 30
#: Folds used to score the paired book Brier out of sample. Grouped by fixture,
#: so the two or three sides of one game never straddle a fold.
_OOS_FOLDS = 5
#: Settled fixtures a segment needs before its held-out score may decide
#: sufficiency. Below this the fit-versus-base-rate comparison is noise: the
#: Brier estimate's standard error is roughly 0.35/sqrt(n), so at 40 fixtures it
#: is about +/-0.055 — several times the gap being judged — and a coin-flip
#: segment would drift in and out of ``sufficient`` on how the folds fell. Small
#: segments therefore keep the strict, deterministic raw verdict; only a segment
#: with room for the comparison gets the benefit of its own fit.
_OOS_BASE_RATE_MIN_GAMES = 200
#: How far a paired book Brier may sit above the uninformative uniform split
#: before the benchmark is declared "not a book": ``uniform + max(FLOOR, K*SE)``.
#:
#: The verdict used to be zero-tolerance: any book a hair worse than uniform was
#: refused, and it refused real ones — NBA spread 2026-12-02 at 0.250151 (an
#: excess of 0.00015 over 0.25, on 30 paired games) and NHL total 2026-12-03 at
#: 0.258314, a book the model BEAT by 0.0041 on the same fixtures. A tolerance
#: that grows with the Brier's own sampling error is the fix, but the plug-in SE
#: alone is not enough: on a coin-flip market (every total, and any market priced
#: near even money) each contribution is ~0.25 whatever the outcome, so the SE
#: collapses to a few thousandths of a Brier and the test loses all tolerance
#: exactly where the false positives live — the NHL total above has SE 0.0028 on
#: 33 games, so 3*SE is 0.0084 against that book's 0.0083 excess, a margin of one
#: ten-thousandth. FLOOR is what protects those markets. 0.01 costs no detection:
#: on a coin-flip market a flipped benchmark is indistinguishable from a real one
#: at any threshold, so there is nothing there to catch, and moneyline-scale
#: corruption is caught by the dispersion term instead.
BOOK_BENCHMARK_SE_FLOOR = 0.01
#: One-sided ~99.9% band under n >= 30 normality. Do not tune per segment: a
#: per-segment k is just a threshold in disguise.
BOOK_BENCHMARK_SE_K = 3.0
_EPS = 1e-6

#: Two-way complementary markets are mirror images: the away side of a 2-way
#: moneyline is exactly ``1 - p_home`` and ``under`` is exactly ``1 - p_over``.
#: Fitting one intercept per side on such a market is unidentifiable (the two
#: pull in opposite directions and cancel to ~0), so ONE signed intercept is fit
#: instead and applied with the sign below.
_SELECTION_SIGNS = {"home": 1.0, "over": 1.0, "away": -1.0, "under": -1.0}


def logit(probability: float) -> float:
    clipped = min(max(probability, _EPS), 1.0 - _EPS)
    return math.log(clipped / (1.0 - clipped))


def sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def _weighted(values: Sequence[Tuple[float, int]], weights: Optional[Sequence[float]]) -> List[Tuple[float, int, float]]:
    pairs = [(float(p), int(y)) for p, y in values]
    if weights is None:
        return [(p, y, 1.0) for p, y in pairs]
    return [(p, y, float(w)) for (p, y), w in zip(pairs, weights)]


def brier_score(
    pairs: Iterable[Tuple[float, int]], weights: Optional[Sequence[float]] = None
) -> Optional[float]:
    """Weighted mean squared error of probabilities against 0/1 outcomes.

    A segment's rows are correlated: one fixture emits one row per side, so an
    unweighted mean would let a five-market game outvote a single-market one.
    Callers pass ``1 / rows_for_game`` per row so every fixture carries weight
    exactly 1.0.
    """
    values = _weighted(list(pairs), weights)
    total = sum(w for _, _, w in values)
    if not values or total <= 0.0:
        return None
    return sum(w * (p - y) ** 2 for p, y, w in values) / total


def _weighted_se(values: Sequence[float], weights: Sequence[float]) -> Optional[float]:
    """Standard error of a weighted mean, taken from the spread of its own terms.

    ``None`` when there are fewer than two contributions to measure a spread
    with. Callers that size a *tolerance* on this must fall back to a floor, not
    to zero: "no spread measurable" is not "no noise possible".
    """
    if len(values) < 2:
        return None
    if len(weights) != len(values):
        weights = [1.0] * len(values)
    total = sum(weights)
    if total <= 0.0:
        return None
    mean = sum(w * v for v, w in zip(values, weights)) / total
    variance = sum(w * (v - mean) ** 2 for v, w in zip(values, weights)) / max(total - 1.0, 1.0)
    return math.sqrt(max(variance, 0.0) / total)


def base_rate_brier(
    pairs: Iterable[Tuple[float, int]], weights: Optional[Sequence[float]] = None
) -> Optional[float]:
    """Brier of always predicting the sample's own base rate (naive baseline)."""
    values = _weighted(list(pairs), weights)
    total = sum(w for _, _, w in values)
    if not values or total <= 0.0:
        return None
    rate = sum(w * y for _, y, w in values) / total
    return sum(w * (rate - y) ** 2 for _, y, w in values) / total


def fit_platt(
    pairs: Sequence[Tuple[float, int]],
    *,
    prior_strength: float = 10.0,
    iterations: int = 400,
    learning_rate: float = 0.08,
    weights: Optional[Sequence[float]] = None,
) -> Tuple[float, float]:
    """Fit ``sigmoid(a * logit(p) + b)`` with an L2 pull toward identity.

    Deterministic gradient descent keeps this dependency-free and reproducible
    (no scipy/numpy). ``prior_strength`` shrinks small samples toward the raw
    model, which is the honest default when a segment has just cleared 30.
    ``weights`` carry the per-fixture ``1 / rows_for_game`` correction, so the
    prior is not diluted by games that happen to quote more markets.
    """
    if not pairs:
        return 1.0, 0.0
    rows = _weighted(pairs, weights)
    total_weight = sum(w for _, _, w in rows) or float(len(rows))
    a, b = 1.0, 0.0
    for _ in range(iterations):
        grad_a = prior_strength * (a - 1.0)
        grad_b = prior_strength * b
        for probability, outcome, weight in rows:
            x = logit(probability)
            error = weight * (sigmoid(a * x + b) - outcome)
            grad_a += error * x
            grad_b += error
        a -= learning_rate * grad_a / (total_weight + prior_strength)
        b -= learning_rate * grad_b / (total_weight + prior_strength)
        a = min(max(a, 0.05), 5.0)
        b = min(max(b, -3.0), 3.0)
    return a, b


def devig_probability(
    side_prices: Dict[str, float],
    selection: str,
    selected_price: Optional[float] = None,
    *,
    allow_single_side_fallback: bool = False,
) -> Optional[float]:
    """Book's fair probability for ``selection``: multiplicative vig removal.

    ``side_prices`` is ONE snapshot's full quote (``{"home": 1.91, ...}``), so
    normalizing ``1 / price`` across it removes that book's margin and nothing
    else. Only finite prices above 1.0 take part: a suspended/absent side is
    missing evidence, not a 0% or 100% chance.

    ``selected_price`` is the price the record actually used for this wager. If
    the snapshot disagrees with it by more than 1e-6 the quote is stale (or from
    a different book), and normalizing across a stale quote would import another
    snapshot's vig — so the raw implied ``1 / selected_price`` is returned
    instead. Returns ``None`` rather than anything outside ``(0, 1)``.

    ``allow_single_side_fallback`` decides what a quote with fewer than two
    usable sides means. ``False`` (the paired-gate default) means "not a
    devigged number": a one-sided snapshot cannot show what the book made the
    OTHER side, so gating a model against it would compare against vig.
    ``True`` (the ledger default) accepts the raw implied ``1 / selected_price``
    for that leg, because a compacted one-sided leg still has a real price and
    dropping it would hide settled evidence from the ledger.
    """
    prices: Dict[str, float] = {}
    for side, price in (side_prices or {}).items():
        try:
            value = float(price)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 1.0:
            prices[str(side)] = value
    implied: Optional[float] = None
    if selected_price is not None:
        try:
            recorded = float(selected_price)
        except (TypeError, ValueError):
            recorded = None
        if recorded is not None and recorded > 1.0:
            implied = 1.0 / recorded
            if not 0.0 < implied < 1.0:
                implied = None
    price = prices.get(selection)
    if price is None:
        # No usable side for this selection at all: the recorded price is the
        # only evidence left, and only a caller that accepts a one-sided quote
        # may use it.
        return implied if allow_single_side_fallback else None
    if selected_price is not None:
        try:
            recorded = float(selected_price)
        except (TypeError, ValueError):
            recorded = None
        if recorded is None or abs(recorded - price) > 1e-6:
            # Stale/foreign quote: never normalize across it. The strict caller
            # gets nothing at all — a vigged ``1 / selected_price`` is what
            # ``allow_single_side_fallback`` exists to refuse, and returning it
            # here silently bypassed that contract.
            return implied if allow_single_side_fallback else None
    if len(prices) < 2:
        return implied if allow_single_side_fallback else None
    implied_probabilities = {side: 1.0 / value for side, value in prices.items()}
    total = sum(implied_probabilities.values())
    if total <= 0.0:
        return None
    probability = implied_probabilities[selection] / total
    return probability if 0.0 < probability < 1.0 else None


def _fit_platt_grouped(
    samples: Sequence[Tuple[float, int, float, str, float]],
    *,
    prior_strength: float,
    iterations: int,
    learning_rate: float,
) -> Tuple[float, Dict[str, float]]:
    """Fit a shared slope plus one intercept per group, signed per row.

    A row is ``(x, outcome, weight, group, sign)`` and predicts
    ``sigmoid(a * x + sign * b[group])``. Two-way complementary markets use ONE
    group with ``sign = +1`` for home/over and ``-1`` for away/under: the fit
    then measures a real one-sided bias instead of averaging it away. A 3-way
    market uses one group per selection with ``sign = +1``, so each class keeps
    its own intercept. Same deterministic descent and L2 pull to identity as
    :func:`fit_platt`.
    """
    groups = sorted({sample[3] for sample in samples})
    total_weight = sum(sample[2] for sample in samples) or float(len(samples))
    denominator = total_weight + prior_strength
    a = 1.0
    b = {group: 0.0 for group in groups}
    for _ in range(iterations):
        grad_a = prior_strength * (a - 1.0)
        grad_b = {group: prior_strength * b[group] for group in groups}
        for x, outcome, weight, group, sign in samples:
            error = weight * (sigmoid(a * x + sign * b[group]) - outcome)
            grad_a += error * x
            grad_b[group] += error * sign
        a -= learning_rate * grad_a / denominator
        a = min(max(a, 0.05), 5.0)
        for group in groups:
            b[group] -= learning_rate * grad_b[group] / denominator
            b[group] = min(max(b[group], -3.0), 3.0)
    return a, b


@dataclass
class Observation:
    segment: Tuple[str, str, str, str]
    probability: float
    outcome: Optional[int]  # 1 win, 0 loss, None push/void
    result_day: str  # SAST day the result became known
    game_id: str = ""  # fixture the row came from, for per-game weighting
    selection: str = ""  # row's class ("home"/"draw"/"away", "over"/"under", ...)
    #: Devigged probability the book quoted for this same wager, when a pre-tip
    #: quote exists. Paired with ``probability`` it measures the model against
    #: the market on exactly the fixtures both priced; rows without it are
    #: skipped by the book comparison instead of being scored against nothing.
    book_probability: Optional[float] = None
    #: The same devigged probability from the fixture's OPENING pre-tip
    #: snapshot, when one exists (see ``Store.opening_pre_tip_side_prices``).
    #: ``None`` means "no opening quote": a fixture whose only pre-tip snapshot
    #: is its close has no measurable movement, and must not be silently
    #: credited with one by copying the close.
    book_probability_open: Optional[float] = None
    #: Warehouse identity of the forecast row this observation came from, and
    #: that row's provenance (``'live'`` / ``'walk_forward_seed'``). Both exist
    #: for the round-3 governance sidecar: the per-freeze
    #: ``calibration_inputs_hash`` is taken over exactly these ids, and the
    #: provenance breakdown is what makes a backfill-induced population change
    #: visible at every freeze.
    forecast_id: str = ""
    provenance: str = ""


def _class_frequency_baseline(
    rows: List[Observation], weights: List[float]
) -> Optional[float]:
    """Brier of always predicting each selection's realized frequency.

    The pooled base rate is vacuous for two-sided moneyline (home+away rows
    pool to rate exactly 0.5 -> baseline 0.2500) and near-vacuous for 1X2
    (rate exactly 1/3 -> baseline 0.2222): every game contributes one win, so
    the pooled rate carries no class information and any model with residual
    signal passes ``not_better_than_base_rate`` even when it is worse than
    blindly predicting the realized home/draw/away frequencies. This baseline
    scores the strongest prediction that uses no team information — each
    selection graded at its realized win frequency — so a model must beat the
    actual class base rates, not coin-flipping odds. For balanced two- and
    three-class moneyline segments it is equal or tighter than the pooled
    baseline. Rows without a selection label (legacy callers, tests) fall
    back to the pooled base rate.
    """
    if not rows or any(not row.selection for row in rows):
        return None
    wins: Dict[str, int] = {}
    total: Dict[str, int] = {}
    for row in rows:
        total[row.selection] = total.get(row.selection, 0) + 1
        wins[row.selection] = wins.get(row.selection, 0) + (1 if row.outcome == 1 else 0)
    baseline_pairs = [
        (wins[row.selection] / total[row.selection], int(row.outcome)) for row in rows
    ]
    return brier_score(baseline_pairs, weights)


def _selection_mode(rows: Sequence[Observation]) -> str:
    """Which intercept structure a segment's history supports.

    ``directional``: every row is labelled and the labels form a two-way
    complementary pair (``{home, away}`` or ``{over, under}``).
    ``per_class``: every row is labelled otherwise (a 3-way home/draw/away).
    ``pooled``: unlabelled rows (legacy callers, tests) — one shared intercept.
    """
    labels = {row.selection for row in rows}
    if not rows or any(not row.selection for row in rows):
        return "pooled"
    # A subset of ONE complementary pair is directional even before both sides
    # have appeared: the sign map then gives the unseen side ``-b_dir``, which is
    # the assumption the fit is built on. Requiring both sides here sent a
    # ``{home}``-only history to ``per_class``, where ``away`` kept a 0.0 offset
    # and the pair summed to 0.968..1.048 instead of 1 — and the mode flipped
    # again the day the other side first settled.
    if labels <= {"home", "away"} or labels <= {"over", "under"}:
        return "directional"
    return "per_class"


def _fit_report(
    report: CalibrationReport,
    rows: Sequence[Observation],
    pairs: Sequence[Tuple[float, int]],
    weights: Sequence[float],
) -> None:
    """Fit the intercept structure the segment's history supports."""
    mode = _selection_mode(rows)
    if mode == "pooled":
        # Byte-for-byte the pre-existing fit: one shared slope and intercept.
        report.a, report.b = fit_platt(pairs, weights=weights)
        return
    if mode == "directional":
        samples = [
            (logit(row.probability), int(row.outcome), weight, "dir", _SELECTION_SIGNS[row.selection])
            for row, weight in zip(rows, weights)
        ]
        report.a, fitted = _fit_platt_grouped(
            samples, prior_strength=10.0, iterations=400, learning_rate=0.08
        )
        report.b_dir = fitted["dir"]
        report.directional = True
        report.b = 0.0
        return
    samples = [
        (logit(row.probability), int(row.outcome), weight, row.selection, 1.0)
        for row, weight in zip(rows, weights)
    ]
    report.a, fitted = _fit_platt_grouped(
        samples, prior_strength=10.0, iterations=400, learning_rate=0.08
    )
    report.b_by_class = dict(fitted)
    report.per_class = True
    report.b = 0.0


def _market_probabilities(
    report: "CalibrationReport", rows: Sequence[Observation]
) -> List[float]:
    """Calibrated probabilities for the rows of ONE fixture, ordered as given.

    Identical to calling ``report.calibrate`` per row for every 2-way and
    unlabelled segment. For a ``per_class`` market whose full class set is
    present it renormalises the tuple to sum to 1.0 — see
    :meth:`CalibrationReport.calibrate_market`.
    """
    calibrated = report.calibrate_market(
        {str(row.selection): float(row.probability) for row in rows}
    )
    return [calibrated[str(row.selection)] for row in rows]


def _fold_published_probabilities(
    report: "CalibrationReport",
    rows: Sequence[Observation],
    pairs: Sequence[Tuple[float, int]],
    weights: Sequence[float],
    targets: Sequence[Observation],
    *,
    folds: int = _OOS_FOLDS,
) -> List[float]:
    """Out-of-sample probability this segment publishes for each TARGET row.

    ``targets`` are the rows whose published probability is wanted (the paired
    book rows, or every row when the base-rate test is being judged); ``rows``
    is always the training pool, so held-out folds still learn from all the
    history that is not being scored.

    Scoring a row with a curve fitted on data that contains it measures
    in-sample luck, not skill: on a 30-game live-only segment whose model equals
    the book, that score declared ``beats_book`` in 261 of 261 tenable segments
    (mean optimism +0.0077 Brier). Every target row is therefore scored by a
    fold that never saw its FIXTURE: ``game_id`` is the grouping unit, so both
    sides (or all three classes) of one game always land in the same held-out
    fold, and each training set is still all non-paired history plus the other
    folds — no lane loses its book evidence, which is what an ``exclude
    targets`` fold would have done to a live-only lane.
    """
    fixtures = sorted({str(row.game_id) for row in targets if row.game_id})
    if len(fixtures) < 2:
        # One paired fixture cannot be held out of anything. Score it with the
        # published curve and accept the single in-sample element.
        return [report.calibrate(row.probability, row.selection) for row in targets]
    k = max(2, min(int(folds), len(fixtures)))
    fold_of = {game_id: index % k for index, game_id in enumerate(fixtures)}
    published: List[float] = [0.0] * len(targets)
    for fold in range(k):
        held = {game_id for game_id, index in fold_of.items() if index == fold}
        train = [index for index, row in enumerate(rows) if str(row.game_id) not in held]
        # A fresh intercept structure per fold: copying ``report`` would carry
        # the full-history fit into its own held-out score.
        shadow = copy.copy(report)
        shadow.a, shadow.b, shadow.b_dir = 1.0, 0.0, 0.0
        shadow.directional, shadow.per_class = False, False
        shadow.b_by_class = {}
        shadow.sufficient = True
        if train:
            _fit_report(
                shadow,
                [rows[index] for index in train],
                [pairs[index] for index in train],
                [weights[index] for index in train],
            )
        by_fixture: Dict[str, List[int]] = {}
        for index, row in enumerate(targets):
            if str(row.game_id) in held:
                by_fixture.setdefault(str(row.game_id), []).append(index)
        for indices in by_fixture.values():
            for index, probability in zip(
                indices, _market_probabilities(shadow, [targets[i] for i in indices])
            ):
                published[index] = probability
    return published


def _published_book_probabilities(
    report: "CalibrationReport",
    rows: Sequence[Observation],
    pairs: Sequence[Tuple[float, int]],
    weights: Sequence[float],
    book_rows: Sequence[Observation],
    *,
    folds: int = _OOS_FOLDS,
) -> List[float]:
    """Paired rows scored by the probability the segment actually publishes.

    An unfitted segment has nothing to fold, so its raw probability is what it
    would publish and what it is judged on.
    """
    if not report.sufficient:
        return [float(row.probability) for row in book_rows]
    return _fold_published_probabilities(
        report, rows, pairs, weights, book_rows, folds=folds
    )


def _oos_brier(
    report: "CalibrationReport",
    rows: Sequence[Observation],
    pairs: Sequence[Tuple[float, int]],
    weights: Sequence[float],
) -> Optional[float]:
    """Brier of the fold-fitted probability over EVERY row, or ``None``.

    The base-rate test has to judge the number the segment would publish, not
    the raw tilt: a model that is merely miscalibrated can look worse than
    "always predict the base rate" while its calibrated probability is better,
    and withholding the fit for failing that test is a deadlock — fixing it is
    precisely what the fit is for. ``None`` means "not measurable" (too few
    fixtures to hold one out), which keeps the old, stricter verdict.
    """
    if len(rows) < 4 or any(not row.game_id for row in rows):
        return None
    published = _fold_published_probabilities(report, rows, pairs, weights, rows)
    scored = [
        (probability, int(row.outcome), weight)
        for probability, row, weight in zip(published, rows, weights)
        if 0.0 < probability < 1.0
    ]
    if len(scored) < 4:
        return None
    return brier_score([(p, y) for p, y, _ in scored], [w for _, _, w in scored])


@dataclass
class CalibrationReport:
    segment: Tuple[str, str, str, str]
    n: int
    brier: Optional[float]
    baseline_brier: Optional[float]
    a: float = 1.0
    b: float = 0.0
    sufficient: bool = False
    brier_cap: float = DEFAULT_BRIER_CAP_2WAY
    min_samples: int = DEFAULT_MIN_SAMPLES
    n_games: int = 0
    #: Signed intercept for a two-way complementary market (``{home, away}`` or
    #: ``{over, under}``), applied with ``+1`` on home/over and ``-1`` on
    #: away/under. ``b`` stays 0.0 in that mode: a pooled intercept across
    #: mirrored rows is unidentifiable and fits to ~0 by construction.
    b_dir: float = 0.0
    directional: bool = False
    #: Per-selection intercepts for a 3-way market (home/draw/away).
    b_by_class: Dict[str, float] = field(default_factory=dict)
    per_class: bool = False
    #: Paired model-vs-book Brier over fixtures where BOTH a model and a devigged
    #: book probability exist. Same per-fixture weighting as ``brier``.
    book_brier: Optional[float] = None
    #: Brier of the probability this segment actually PUBLISHES (the calibrated
    #: one once the fit exists) over the same fixtures the book priced. See
    #: :meth:`CalibrationBook.report` for why raw numbers are not used here.
    paired_model_brier: Optional[float] = None
    n_book_games: int = 0
    min_book_brier_games: int = DEFAULT_MIN_BOOK_BRIER_GAMES
    #: The paired verdict, once there are enough paired fixtures: ``True`` when
    #: the model's Brier beats the devigged book on the same games, ``False``
    #: when it trails it, ``None`` while the evidence is too thin to say. Scored
    #: by fixture-grouped held-out folds, never by the curve that fitted those
    #: games.
    #: Deliberately NOT a ``reasons`` entry: a segment that trails the book must
    #: still be FITTED (that is the only way Platt can correct the tilt that
    #: makes it trail), so this gates ticket eligibility, not calibration.
    beats_book: Optional[bool] = None
    #: Brier of the fold-fitted probability against this segment's own base
    #: rate, filled in only when the RAW probability fails that test. ``None``
    #: means the published number could not be measured out of sample (too few
    #: fixtures), and the raw verdict stands. See :func:`_oos_brier`.
    oos_brier: Optional[float] = None
    #: ``True`` when the paired book probabilities score WORSE than an
    #: uninformative uniform split (0.25 on a two-way market), which no real
    #: devigged quote does on a settled sample. It means the benchmark itself is
    #: broken — the wrong snapshot or the wrong side was paired — so "beats the
    #: book" proves nothing and must not admit a ticket. Checked only where the
    #: caller supplies ``uniform_brier`` (two-way markets): the 3-way analogue
    #: has a different scale and is deliberately not covered.
    book_benchmark_implausible: bool = False
    #: Plug-in SE of the paired book Brier over the fixtures it priced, and the
    #: threshold that verdict was compared against. Persisted so an audit can
    #: recompute "was this benchmark refused fairly?" from the receipt without
    #: refitting anything.
    book_benchmark_se: Optional[float] = None
    book_benchmark_threshold: Optional[float] = None
    #: The same paired comparison against each fixture's OPENING pre-tip price
    #: instead of its closing one. Same fixtures, same fold-fitted model
    #: probabilities — only the benchmark price differs, so the two deltas are
    #: comparable and their difference is the price movement, not a skill change.
    #:
    #: This exists because a model can only fairly be asked to beat a price it
    #: could have bet at. The close is the sharpest number in the market and the
    #: latest; a model that trails the close but beats the open is not a broken
    #: model, it is a model whose edge the market already took. Keeping the two
    #: verdicts separate and both published is what lets a reader tell those
    #: apart, and it is deliberately NOT a second gate: ``beats_book`` remains
    #: the close verdict, so no lane's admission rule changed when this arrived.
    opening_book_brier: Optional[float] = None
    paired_model_brier_vs_open: Optional[float] = None
    n_book_games_open: int = 0
    #: How many paired fixtures carried BOTH an opening and a closing snapshot
    #: that differ. Only those can show movement; the rest are one-snapshot
    #: fixtures where open == close by construction.
    n_book_games_moved: int = 0
    reasons: List[str] = field(default_factory=list)
    calibration_inputs: Optional[Dict[str, Optional[int]]] = None

    @property
    def skill(self) -> Optional[float]:
        if self.brier is None or not self.baseline_brier:
            return None
        return 1.0 - self.brier / self.baseline_brier

    @property
    def platt_b(self) -> float:
        """Backward-compatible intercept: the signed one where it exists."""
        return self.b_dir if self.directional else self.b

    @property
    def brier_delta(self) -> Optional[float]:
        """Model minus book Brier: positive means the book was sharper."""
        if self.book_brier is None or self.paired_model_brier is None:
            return None
        return self.paired_model_brier - self.book_brier

    @property
    def brier_delta_vs_open(self) -> Optional[float]:
        """Model minus OPENING book Brier: positive means the opening was sharper.

        The pair to :attr:`brier_delta`. On the same fixtures and the same
        model probabilities, ``brier_delta < brier_delta_vs_open`` means the
        line moved toward the model (the model was early); the reverse means it
        moved away.
        """
        if self.opening_book_brier is None or self.paired_model_brier_vs_open is None:
            return None
        return self.paired_model_brier_vs_open - self.opening_book_brier

    def calibrate(self, probability: float, selection: str = "") -> float:
        """Calibrated probability for one selection of this segment.

        Two-way complementary markets apply the signed intercept so the two
        sides stay exactly complementary (``p_home + p_away == 1``). Three-way
        markets use the selection's own intercept. An unlabelled call — legacy
        callers and tests — falls back to the shared intercept, which is 0.0
        whenever the fit was class-aware.
        """
        if not self.sufficient:
            return probability
        offset = self.b
        if self.directional:
            offset = _SELECTION_SIGNS.get(selection, 0.0) * self.b_dir
        elif self.per_class and selection:
            offset = self.b_by_class.get(selection, 0.0)
        return min(max(sigmoid(self.a * logit(probability) + offset), _EPS), 1.0 - _EPS)

    def calibrate_market(self, raw_by_selection: Dict[str, float]) -> Dict[str, float]:
        """Calibrated probabilities for one fixture's whole market, on the simplex.

        A ``per_class`` fit gives every class its own intercept, so calibrating
        ``{home, draw, away}`` independently does not preserve ``sum == 1``: with
        a measured spread of 0.954..1.051 the model claimed, at fair odds, edges
        of +3%..+11% that exist only because the tuple over-counts the outcome
        space — inside the 15% sanity cap, so those legs traded. Renormalising
        once across the FULL class set restores the invariant.

        Two cases are deliberately left alone. ``directional`` is already exact
        (``p + (1-p)`` to 2e-16) and renormalising it would only add float noise.
        A partial tuple — one class missing because its quote was not available —
        is not renormalised either: the missing mass is unknown, so dividing by
        the partial sum would inflate the classes that happen to be present.
        """
        calibrated = {
            str(key): self.calibrate(float(value), str(key))
            for key, value in raw_by_selection.items()
        }
        if not (self.per_class and self.sufficient) or len(calibrated) < 2:
            return calibrated
        if not set(calibrated) >= set(self.b_by_class):
            return calibrated
        total = sum(calibrated.values())
        if total <= 0.0:
            return calibrated
        return {
            key: min(max(value / total, _EPS), 1.0 - _EPS)
            for key, value in calibrated.items()
        }

    def to_dict(self) -> Dict[str, object]:
        return {
            "calibration_version": CALIBRATION_VERSION,
            "segment": {
                "league": self.segment[0],
                "market": self.segment[1],
                "period": self.segment[2],
                "source": self.segment[3],
            },
            "status": "calibrated" if self.sufficient else "provisional",
            "n": self.n,
            "n_games": self.n_games,
            "calibration_inputs": self.calibration_inputs,
            "minimum_samples": self.min_samples,
            "sufficient_for_accas": self.sufficient,
            "brier_score": None if self.brier is None else round(self.brier, 6),
            # Population labels (D4): three Brier-family numbers ship in this
            # one block and they are NOT comparable. brier_score is the cap
            # input over ALL settled history (mostly seeded, mostly unquoted,
            # raw probabilities); book_brier/paired_model_brier/
            # brier_delta_vs_book are the paired, out-of-sample, published-
            # probability comparison; a receipt-side graded-subset statistic is
            # a reproduction tool. Only the paired delta, armed at
            # n_book_games >= min_book_brier_games, answers "model vs book".
            "brier_population": (
                "all settled rows with outcomes; RAW probabilities; weighted "
                "1/rows_for_game. Gate cap input only - not comparable to "
                "book_brier."
            ),
            "paired_population": (
                "settled fixtures with a usable two-sided devigged pre-tip "
                "quote; model side scored fold-fitted out of sample."
            ),
            "verdict_authority": (
                "brier_delta_vs_book over paired_population, armed at "
                "n_book_games >= min_book_brier_games, is the only "
                "model-vs-book verdict this repo publishes."
            ),
            "brier_cap": self.brier_cap,
            "base_rate_brier": (
                None if self.baseline_brier is None else round(self.baseline_brier, 6)
            ),
            "skill_vs_base_rate": None if self.skill is None else round(self.skill, 6),
            "platt": {
                "a": round(self.a, 6),
                "b": round(self.platt_b, 6),
                "directional": self.directional,
                "per_class": self.per_class,
                "b_dir": round(self.b_dir, 6) if self.directional else None,
                "b_by_class": (
                    {key: round(value, 6) for key, value in sorted(self.b_by_class.items())}
                    if self.per_class
                    else {}
                ),
            },
            "book_brier": None if self.book_brier is None else round(self.book_brier, 6),
            "paired_model_brier": (
                None if self.paired_model_brier is None else round(self.paired_model_brier, 6)
            ),
            "n_book_games": self.n_book_games,
            "brier_delta_vs_book": (
                None if self.brier_delta is None else round(self.brier_delta, 6)
            ),
            # A SECOND verdict, not a second gate. "beat the close" and "beat
            # the open" answer different questions and both are published; the
            # admission rule still reads ``beats_book`` above. A receipt that
            # omits these keys was frozen before opening capture existed, and a
            # reader must treat absence as "not measured", never as "tied".
            "opening_book_brier": (
                None
                if self.opening_book_brier is None
                else round(self.opening_book_brier, 6)
            ),
            "paired_model_brier_vs_open": (
                None
                if self.paired_model_brier_vs_open is None
                else round(self.paired_model_brier_vs_open, 6)
            ),
            "brier_delta_vs_open": (
                None
                if self.brier_delta_vs_open is None
                else round(self.brier_delta_vs_open, 6)
            ),
            "n_book_games_open": self.n_book_games_open,
            "n_book_games_moved": self.n_book_games_moved,
            "beats_book": self.beats_book,
            "book_benchmark_implausible": self.book_benchmark_implausible,
            "book_benchmark_se": (
                None if self.book_benchmark_se is None else round(self.book_benchmark_se, 6)
            ),
            "book_benchmark_threshold": (
                None
                if self.book_benchmark_threshold is None
                else round(self.book_benchmark_threshold, 6)
            ),
            "oos_brier": None if self.oos_brier is None else round(self.oos_brier, 6),
            "reasons": list(self.reasons),
        }


class CalibrationBook:
    """Segment-keyed settled observations with strict day-boundary filtering."""

    def __init__(self, *, track_inputs: bool = False) -> None:
        self._rows: Dict[Tuple[str, str, str, str], List[Observation]] = {}
        self._inputs: Optional[List[Tuple[Tuple[str, str, str, str], str, str, str, str, Optional[int], str]]] = (
            [] if track_inputs else None
        )

    def record_input(
        self,
        segment: Tuple[str, str, str, str],
        result_day: str,
        game_id: str,
        status: str,
        forecast_id: str = "",
        outcome: Optional[int] = None,
        provenance: str = "",
    ) -> None:
        """Track each warehouse row once; the audit never affects calibration.

        The trailing identity fields (forecast_id, outcome, provenance) feed the
        round-3 governance sidecar only: they change what is RECORDED about the
        calibration population, never what is IN it.
        """
        if self._inputs is not None:
            self._inputs.append(
                (tuple(segment), result_day, game_id, status, forecast_id, outcome, provenance)
            )

    def calibration_inputs(
        self, as_of_day: str, segment: Optional[Tuple[str, str, str, str]] = None
    ) -> Optional[Dict[str, Optional[int]]]:
        """Partition distinct games; rows_offered are scorable rows after expansion.

        An included game can also have unscorable rows; expose that overlap
        separately. Push-only games are not unresolved, but contribute no n.
        Missing identities make every game count unavailable, not a fake fixture.
        """
        if self._inputs is None:
            return None
        selected = [item for item in self._inputs
                    if item[1] < as_of_day and (segment is None or item[0] == segment)]
        missing_ids = sum(not game_id for _, _, game_id, _, *_ in selected)
        by_game: Dict[str, set[str]] = {}
        for _, _, game_id, status, *_ in selected:
            if game_id:
                by_game.setdefault(game_id, set()).add(status)
        groups = Counter()
        for statuses in by_game.values():
            if "scored" in statuses:
                groups["included"] += 1
            elif "no_regulation" in statuses:
                groups["no_regulation"] += 1
            elif "unresolved" in statuses:
                groups["unresolved"] += 1
            else:
                groups["push_only"] += 1
        return {
            "games_offered": None if missing_ids else len(by_game),
            "games_included": None if missing_ids else groups["included"],
            "games_excluded_no_regulation": None if missing_ids else groups["no_regulation"],
            "games_excluded_unresolved": None if missing_ids else groups["unresolved"],
            "games_excluded_push_only": None if missing_ids else groups["push_only"],
            "games_with_unresolved_rows": (
                None if missing_ids else sum("unresolved" in statuses for statuses in by_game.values())
            ),
            "rows_missing_game_id": missing_ids,
            "rows_seen": len(selected),
            "rows_offered": sum(status == "scored" for _, _, _, status, *_ in selected),
            "rows_no_regulation": sum(status == "no_regulation" for _, _, _, status, *_ in selected),
            "rows_unresolved": sum(status == "unresolved" for _, _, _, status, *_ in selected),
            "rows_push": sum(status == "push" for _, _, _, status, *_ in selected),
        }

    def calibration_sidecar(
        self,
        as_of_day: str,
        segments: Optional[Iterable[Tuple[str, str, str, str]]] = None,
    ) -> Dict[str, Any]:
        """The round-3 governance payload for one freeze — stamp-free.

        Records the calibration population the way the charter requires: total
        rows read, rows by provenance, rows by source, rows by (market,
        period), and a ``calibration_inputs_hash`` — sha256 over the sorted
        ``(forecast_id, outcome)`` pairs the per-segment fits actually consumed
        (scored rows, result day strictly before ``as_of_day``, restricted to
        ``segments`` when given — the segments this freeze reported). No
        wall-clock field goes in: the sidecar must be byte-identical across two
        runs on the same warehouse or ``verify_lane_hash_isolation`` would
        flag it like any other stamp file.
        """
        if self._inputs is None:
            return {"tracked": False}
        reported = set(segments) if segments is not None else None
        by_provenance: Counter = Counter()
        by_source: Counter = Counter()
        by_market_period: Counter = Counter()
        pairs: List[Tuple[str, int]] = []
        pairs_by_segment: Counter = Counter()
        missing_forecast_id = 0
        for seg, result_day, _game_id, status, forecast_id, outcome, provenance in self._inputs:
            by_provenance[provenance or "unknown"] += 1
            by_source[seg[3]] += 1
            by_market_period[f"{seg[1]}|{seg[2]}"] += 1
            if status != "scored" or outcome is None or result_day >= as_of_day:
                continue
            if reported is not None and tuple(seg) not in reported:
                continue
            if not forecast_id:
                missing_forecast_id += 1
            pairs.append((forecast_id, int(outcome)))
            pairs_by_segment["|".join(seg)] += 1
        digest = hashlib.sha256()
        for forecast_id, outcome in sorted(pairs):
            digest.update(f"{forecast_id}\x1f{outcome}".encode("utf-8"))
        return {
            "schema_version": "bullion.calibration_sidecar",
            "total_rows_read": len(self._inputs),
            "rows_by_provenance": dict(sorted(by_provenance.items())),
            "rows_by_source": dict(sorted(by_source.items())),
            "rows_by_market_period": dict(sorted(by_market_period.items())),
            "rows_missing_forecast_id": missing_forecast_id,
            "pairs_used_by_segment": dict(sorted(pairs_by_segment.items())),
            "pairs_used": len(pairs),
            "calibration_inputs_hash": digest.hexdigest(),
        }

    def add(
        self,
        segment: Tuple[str, str, str, str],
        probability: float,
        outcome: Optional[int],
        result_day: str,
        game_id: str = "",
        selection: str = "",
        book_probability: Optional[float] = None,
        book_probability_open: Optional[float] = None,
        forecast_id: str = "",
        provenance: str = "",
    ) -> None:
        book = None if book_probability is None else float(book_probability)
        opening = None if book_probability_open is None else float(book_probability_open)
        self._rows.setdefault(tuple(segment), []).append(
            Observation(
                tuple(segment), float(probability), outcome, str(result_day),
                str(game_id or ""), str(selection or ""), book, opening,
                str(forecast_id or ""), str(provenance or ""),
            )
        )

    def add_many(self, observations: Iterable[Observation]) -> None:
        for observation in observations:
            self.add(
                observation.segment,
                observation.probability,
                observation.outcome,
                observation.result_day,
                observation.game_id,
                observation.selection,
                observation.book_probability,
                observation.book_probability_open,
                observation.forecast_id,
                observation.provenance,
            )

    def settled(self, segment: Tuple[str, str, str, str], as_of_day: str) -> List[Observation]:
        """Observations strictly before ``as_of_day`` (never same-day leakage)."""
        return [
            row
            for row in self._rows.get(tuple(segment), [])
            if row.outcome is not None and row.result_day < as_of_day
        ]

    def report(
        self,
        segment: Tuple[str, str, str, str],
        as_of_day: str,
        *,
        min_samples: int = DEFAULT_MIN_SAMPLES,
        brier_cap: Optional[float] = None,
        cap_vs_base_rate: bool = False,
        min_book_brier_games: int = DEFAULT_MIN_BOOK_BRIER_GAMES,
        uniform_brier: Optional[float] = None,
    ) -> CalibrationReport:
        rows = [row for row in self.settled(segment, as_of_day) if row.outcome is not None]
        pairs = [(row.probability, int(row.outcome)) for row in rows]
        # One fixture emits a row per side (and per market), so ``n`` inflates
        # two to three times per game. Count unique fixtures for the gate and
        # weight each row by 1/rows_for_game so a game contributes exactly 1.0.
        per_game = Counter(row.game_id for row in rows if row.game_id)
        missing_game_id = any(not row.game_id for row in rows)
        # A row without its fixture cannot be weighted per game, and falling
        # back to the raw row count would let 15 two-sided fixtures report as 30
        # "samples" — the exact inflation the per-game gate exists to stop. Fail
        # closed instead, loudly.
        n_games = 0 if missing_game_id else len(per_game)
        weights = [1.0 / per_game[row.game_id] if row.game_id else 1.0 for row in rows]
        cap = DEFAULT_BRIER_CAP_2WAY if brier_cap is None else float(brier_cap)
        # Paired model-vs-book comparison: only rows carrying BOTH a usable
        # devigged book probability and an outcome take part, weighted exactly
        # as the headline Brier is (one fixture = weight 1.0). A row the book
        # never priced is skipped, never scored against nothing. The model side
        # of the pair is filled in AFTER the fit, below.
        book_rows = [
            row
            for row in rows
            if row.book_probability is not None
            and 0.0 < float(row.book_probability) < 1.0
        ]
        book_weights = [
            1.0 / per_game[row.game_id] if row.game_id and row.game_id in per_game else 1.0
            for row in book_rows
        ]
        book_games = {row.game_id for row in book_rows if row.game_id}
        n_book_games = 0 if missing_game_id else len(book_games)
        report = CalibrationReport(
            segment=tuple(segment),
            n=len(pairs),
            n_games=n_games,
            calibration_inputs=self.calibration_inputs(as_of_day, tuple(segment)),
            brier=brier_score(pairs, weights),
            baseline_brier=_class_frequency_baseline(rows, weights)
            or base_rate_brier(pairs, weights),
            brier_cap=cap,
            min_samples=min_samples,
            book_brier=brier_score(
                [(row.book_probability, int(row.outcome)) for row in book_rows],
                book_weights,
            ),
            n_book_games=n_book_games,
            min_book_brier_games=max(int(min_book_brier_games), 0),
        )
        reasons: List[str] = []
        if missing_game_id:
            reasons.append("observations_missing_game_id")
        if n_games < min_samples:
            reasons.append("insufficient_walk_forward_samples")
        # Both accuracy tests below ask the same question — "is the number this
        # segment would PUBLISH good enough?" — and the raw tilt is not that
        # number once a fit exists. Judging the raw probability was a deadlock:
        # ``_fit_report`` only runs for a ``sufficient`` segment, and a
        # miscalibrated model is exactly the one whose raw Brier trips the cap or
        # the base rate, so the fit that would rescue it was withheld for failing
        # the test the fit exists to pass. Production nhl moneyline sat 0.0004
        # Brier behind its own base rate and could never be recalibrated.
        #
        # So when the raw number fails either test, measure the fold-fitted
        # probability (fixture-grouped, held out, never the curve that fitted
        # those games) and judge THAT. ``None`` means "not measurable" — too few
        # fixtures to hold one out — and the raw verdict stands, so no segment
        # becomes sufficient on evidence nobody could score.
        published_brier = report.brier
        raw_fails = (
            report.brier is not None
            and (
                report.brier > cap
                or (
                    cap_vs_base_rate
                    and report.baseline_brier is not None
                    and report.brier >= report.baseline_brier
                )
            )
        )
        if (
            raw_fails
            and not missing_game_id
            and n_games >= _OOS_BASE_RATE_MIN_GAMES
        ):
            report.oos_brier = _oos_brier(report, rows, pairs, weights)
            if report.oos_brier is not None:
                published_brier = report.oos_brier
        if published_brier is not None and published_brier > cap:
            reasons.append("brier_above_cap")
        if (
            cap_vs_base_rate
            and published_brier is not None
            and report.baseline_brier is not None
            and published_brier >= report.baseline_brier
        ):
            reasons.append("not_better_than_base_rate")
        report.reasons = reasons
        report.sufficient = not reasons
        if report.sufficient:
            _fit_report(report, rows, pairs, weights)

        # Score the paired set on the probability this segment PUBLISHES — the
        # calibrated one whenever the fit exists — not on the raw number. The
        # raw probability carries the very tilt Platt exists to remove, so
        # judging it against the book would block lanes whose published
        # probability is fine, and (before this split) it also switched the fit
        # off, which meant ``b_dir`` could never correct the tilt that tripped
        # the comparison.
        #
        # The scoring curve must not have seen the row it scores: fitted on
        # ``rows`` (which contains ``book_rows``) it measured in-sample luck, and
        # a 30-game live-only segment whose model EQUALS the book cleared
        # ``beats_book`` 261 times out of 261. Folded out of sample by fixture,
        # the same segment clears it about half the time, which is what a
        # coin-flip of evidence should say.
        published = _published_book_probabilities(report, rows, pairs, weights, book_rows)
        report.paired_model_brier = brier_score(
            [(probability, int(row.outcome)) for probability, row in zip(published, book_rows)],
            book_weights,
        )
        # The verdict itself: enough paired fixtures, then strictly better than
        # the book. ``None`` is "not enough evidence", which never gates.
        report.beats_book = None
        delta = report.brier_delta
        if (
            report.min_book_brier_games > 0
            and n_book_games >= report.min_book_brier_games
            and delta is not None
        ):
            report.beats_book = delta < 0.0
        # The same comparison against the OPENING price. The model side is
        # reused verbatim: `published` is indexed by position in `book_rows`, so
        # a row with an opening quote at the same index gets exactly the
        # probability the model published for that fixture. Recomputing the fold
        # fit here would produce a different number for the same row and destroy
        # the only thing that makes the two deltas comparable.
        open_positions = [
            index
            for index, row in enumerate(book_rows)
            if row.book_probability_open is not None
            and 0.0 < float(row.book_probability_open) < 1.0
        ]
        open_rows = [book_rows[index] for index in open_positions]
        open_weights = [book_weights[index] for index in open_positions]
        open_games = {row.game_id for row in open_rows if row.game_id}
        report.n_book_games_open = 0 if missing_game_id else len(open_games)
        moved = {
            book_rows[index].game_id
            for index in open_positions
            if abs(
                float(book_rows[index].book_probability)
                - float(book_rows[index].book_probability_open)
            )
            > 1e-9
        }
        report.n_book_games_moved = 0 if missing_game_id else len(moved)
        if open_rows:
            report.opening_book_brier = brier_score(
                [
                    (float(row.book_probability_open), int(row.outcome))
                    for row in open_rows
                ],
                open_weights,
            )
            report.paired_model_brier_vs_open = brier_score(
                [
                    (published[index], int(book_rows[index].outcome))
                    for index in open_positions
                ],
                open_weights,
            )
        # A "book" that scores worse than an uninformative uniform split is not
        # a book: no real devigged quote is anti-predictive on a settled sample,
        # so the paired prices must have come from the wrong snapshot or the
        # wrong side. Beating THAT proves nothing, and the gate fails closed on
        # it rather than admitting a ticket on a broken benchmark.
        #
        # The test carries a tolerance, and the tolerance has two parts. The
        # plug-in SE scales with exactly the sampling noise that made the old
        # zero-tolerance rule reject real books — NHL total 2026-12-03 was
        # refused at 0.2583 against a uniform 0.25 while the model BEAT that
        # book by 0.0041 on the same fixtures. The floor covers the markets the
        # SE cannot: on a coin-flip market every contribution is ~0.25 whatever
        # the outcome, so the SE collapses and 3*SE alone would still sit within
        # a few thousandths of a real book's excess. Below the arming count
        # nothing is judged and the flag stays ``False``.
        if (
            uniform_brier is not None
            and report.book_brier is not None
            and n_book_games >= max(report.min_book_brier_games, 1)
        ):
            contributions = [
                (float(row.book_probability) - int(row.outcome)) ** 2 for row in book_rows
            ]
            se = _weighted_se(contributions, book_weights)
            report.book_benchmark_se = se
            report.book_benchmark_threshold = float(uniform_brier) + max(
                BOOK_BENCHMARK_SE_FLOOR,
                (BOOK_BENCHMARK_SE_K * se) if se is not None else 0.0,
            )
            report.book_benchmark_implausible = (
                report.book_brier > report.book_benchmark_threshold
            )
        return report

    def ledger(self) -> Dict[str, int]:
        return {"|".join(key): len(value) for key, value in self._rows.items()}
