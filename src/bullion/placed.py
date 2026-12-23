"""Bullion card tickets as they were placed, written once.

The card is recomposed from the lane receipts on every tick under the rules in
force that day, so a rule change also changes the tickets of days already bet. On
2026-12-14 three of them did: the card that had printed MODEL at 8 won, 31 lost
printed 13 won, 21 lost a day later. This file is what a later reader can trust:
one line per date and freeze, appended after the freeze and never edited.

Each line carries the settings and the numbers behind every pick, so a ticket can
be studied under the rules that chose it. Results are not stored: they are joined
from the graded lane receipts when read.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

LOG_NAME = "placed.jsonl"


def log_path(localdata: Path) -> Path:
    return Path(localdata) / "bullion" / LOG_NAME


def read_log(localdata: Path) -> List[Dict[str, Any]]:
    path = log_path(localdata)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_log(localdata: Path, rows: Iterable[Dict[str, Any]]) -> int:
    """Append the freezes not on file yet. A freeze already there is never replaced."""
    seen = {(row["date"], row["freeze"]) for row in read_log(localdata)}
    fresh = [row for row in rows if (row["date"], row["freeze"]) not in seen]
    if fresh:
        path = log_path(localdata)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for row in fresh:
                handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    return len(fresh)


def _settle(legs: Sequence[Dict[str, Any]], outcomes: Sequence[Optional[str]]) -> Optional[float]:
    """Profit on one unit, or ``None`` while open. A pushed leg drops out."""
    if any(outcome == "loss" for outcome in outcomes):
        return -1.0
    if not legs or any(outcome not in ("win", "push") for outcome in outcomes):
        return None
    odds = 1.0
    for leg, outcome in zip(legs, outcomes):
        if outcome == "win":
            odds *= float(leg["price"])
    return odds - 1.0


def placed_tickets(log: Sequence[Dict[str, Any]], outcomes: Dict[Tuple[str, str], str]) -> List[Dict[str, Any]]:
    """Every placed ticket with its result. ``outcomes`` is (date, forecast_id) -> grade."""
    out: List[Dict[str, Any]] = []
    for row in log:
        for card, tickets in row["cards"].items():
            for ticket in tickets:
                legs = ticket["legs"]
                flat = _settle(legs, [outcomes.get((row["date"], str(leg["forecast_id"]))) for leg in legs])
                out.append({**ticket, "date": row["date"], "freeze": row["freeze"], "card": card, "flat": flat})
    return out


def card_totals(tickets: Sequence[Dict[str, Any]], card: str) -> Dict[str, Any]:
    mine = [t for t in tickets if t["card"] == card]
    done = [t for t in mine if t["flat"] is not None]
    flat = sum(t["flat"] for t in done)
    return {
        "tickets": len(mine),
        "won": sum(1 for t in done if t["flat"] > 0),
        "lost": sum(1 for t in done if t["flat"] < 0),
        "open": len(mine) - len(done),
        "flat_profit": round(flat, 4),
        "flat_roi": round(flat / len(done), 6) if done else None,
        "units": round(sum(t["flat"] * float(t["stake"]) for t in done), 4),
    }
