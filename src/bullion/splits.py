"""Chronological day splits for walk-forward evaluation.

Extracted from the round-1 audit script so measurement instruments stop
depending on a one-off analysis file. The convention is the one every adopted
result was measured under: distinct days sorted ascending, the first
``1 - holdout_share`` of them are train, the tail is holdout, and a day is never
split across the boundary.
"""

from __future__ import annotations

import math
from typing import Sequence, Tuple


def split_days(
    rows: Sequence[Tuple[str, float, int]], *, holdout_share: float = 0.20
) -> Tuple[int, str]:
    """The day count and the first holdout day of the fixed 80/20 day split.

    ``rows`` are ``(day, probability, outcome)`` triples; only the day is used.
    Returns ``(cutoff, first_holdout_day)`` where ``cutoff`` is the number of
    distinct train days. An empty population returns ``(0, "")``.
    """
    days = sorted({day for day, _p, _y in rows})
    cutoff = math.floor(len(days) * (1.0 - holdout_share))
    return cutoff, (days[cutoff] if cutoff < len(days) else "")
