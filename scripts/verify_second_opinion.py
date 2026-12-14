#!/usr/bin/env python3
"""Audit the arithmetic behind the second-opinion critique, against this repo.

Read-only, deterministic, no sampling. Every number printed here is either a
closed-form statistic or read from the committed receipts, so the argument can
be re-run rather than re-remembered.

Usage:  python3 scripts/verify_second_opinion.py
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bullion.models import LEAGUES  # noqa: E402
from bullion.tickets import (  # noqa: E402
    MIN_ROI_SAMPLES,
    MIN_SHRUNK_ROI,
    settled_pick_history_by_market,
    shadow_pick_history_by_market,
)

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-12-14"


def binomial_cdf(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def weighted_band(rows, as_of: str = AS_OF, half_life: float = 30.0):
    """Mean, standard error and effective n of a band, on its own weights."""
    day0 = date.fromisoformat(as_of)
    weights, xs = [], []
    for day, price, outcome in rows:
        if outcome not in {"win", "loss"} or day >= as_of:
            continue
        age = max((day0 - date.fromisoformat(day)).days, 0)
        weights.append(0.5 ** (age / half_life))
        xs.append((price - 1.0) if outcome == "win" else -1.0)
    total = sum(weights)
    if not total:
        return None
    mean = sum(w * x for w, x in zip(weights, xs)) / total
    var = sum(w * (x - mean) ** 2 for w, x in zip(weights, xs)) / total
    n_eff = total**2 / sum(w * w for w in weights)
    return mean, math.sqrt(var / n_eff), n_eff


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Re-derive the second-opinion critique's arithmetic from closed "
            "forms and the committed receipts (read-only, deterministic)."
        )
    )
    parser.parse_args(argv)
    print("1. power of a 20-row band (the refusal that started this)")
    # THE NULL MATTERS. "No edge" at a price of 1.90 is NOT a fair coin: a coin
    # that wins half the time at 1.90 loses 5% per bet. The no-ROI null is
    # p = 1/1.90, where the expected return is exactly zero. This script first
    # shipped p = 0.50 and printed 0.588 against that wrong null; the honest
    # number for "a 20-row losing run is no evidence at all" is 0.494.
    for label, p in (
        ("no edge @1.90  p=1/1.90", 1 / 1.9),
        ("even-money coin p=0.50", 0.50),
        ("+2% edge @1.90  p=1.02/1.9", 1.02 / 1.9),
    ):
        mode = max(range(21), key=lambda k: math.comb(20, k) * p**k * (1 - p) ** (20 - k))
        print(
            f"   {label:26s} P(X<=10) = {binomial_cdf(10, 20, p):.3f}"
            f"   P(X<=9) = {binomial_cdf(9, 20, p):.3f}"
            f"   most likely X = {mode}"
        )
    sd1 = math.sqrt(0.5 * 0.9**2 + 0.5 * 1.0**2 - 0.05**2)
    print(f"   per-bet sd @1.90 = {sd1:.4f}; sd of the mean over 20 = {sd1 / 20**0.5:.1%}")

    print("\n2. how many settled picks a real test of the +2% floor would need")
    need = (1.645 * sd1 / MIN_SHRUNK_ROI) ** 2
    print(f"   one-sided 95% test of ROI = +2% at sd {sd1:.2f}: n ~ {need:,.0f} picks")
    print(f"   the gate refuses at n = {MIN_ROI_SAMPLES}. It cannot be a test.")

    print("\n3. per-bet log growth at a +2% edge (odds 2.0): f*eps - f^2/2")
    for f in (0.01, 0.02, 0.03, 0.05):
        print(f"   f={f:4.0%}  g = {(f * 0.02 - 0.5 * f * f) * 100:+.4f}% per bet")

    print("\n4. ticket EV: is 0.907/0.823/0.711 a +0.23% per-leg edge, or the vig?")
    for n, ev in ((2, 0.907), (4, 0.823), (7, 0.711)):
        per_leg = ev ** (1 / n)
        print(
            f"   n={n}: 0.95^n = {0.95**n:.4f}   observed {ev:.3f}"
            f"   implied per-leg {per_leg:.4f} ({per_leg - 1:+.2%})"
        )

    print("\n5. can any band in the warehouse actually reject 'no edge' at 95%?")
    localdata = ROOT / "localdata"
    print(f"   {'lane':14s} {'market':9s} {'ch':6s} {'n':>4s} {'mean':>8s} {'se':>6s} {'upper95':>8s}  verdict")
    refusals = defensible = 0
    for key, league in sorted(LEAGUES.items()):
        lane_dir = localdata / league.lane
        if not (lane_dir / "auto_tickets_performance.json").exists():
            continue
        channels = (
            ("clean", settled_pick_history_by_market(localdata, league, clean_only=True)),
            ("shadow", shadow_pick_history_by_market(localdata, league, as_of_day=AS_OF)),
        )
        for channel, history in channels:
            for market, rows in sorted(history.items()):
                if len(rows) < MIN_ROI_SAMPLES:
                    continue
                band = weighted_band(rows)
                if band is None:
                    continue
                mean, se, n_eff = band
                shrunk = mean * n_eff / (n_eff + 5.0)
                upper = mean + 1.645 * se
                if shrunk < 0:
                    refusals += 1
                    can = upper < MIN_SHRUNK_ROI
                    defensible += can
                    verdict = "reject" if can else "noise"
                else:
                    verdict = "-"
                print(
                    f"   {key:14s} {market:9s} {channel:6s} {len(rows):4d} "
                    f"{mean:+8.3f} {se:6.3f} {upper:+8.3f}  {verdict}"
                )
    print(
        f"\n   {defensible} of {refusals} refusals can reject 'no edge' at 95%."
        " The rest are decisions on a posterior, not verdicts on evidence."
    )


if __name__ == "__main__":
    main()
