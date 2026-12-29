"""MODEL is retired forward-only from ``MODEL_RETIRED_FROM``.

Pins the two halves of the switch: the card stops placing from the retirement
date, and dates before it still reproduce, so no committed receipt is rewritten.
The card stays registered rather than being deleted, because deleting it would
drop the 96-ticket record from the rendered history. Evidence for the retirement
is in the comment on ``MODEL_RETIRED_FROM``.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _autobet():
    path = Path(__file__).resolve().parents[1] / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_retired_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: Three leagues so the card can fill its two-leg minimum under ``max_per_league``.
LEAGUES = ("nba", "nhl", "nfl")


def _pool(date: str) -> dict:
    return {
        date: [
            {
                "date": date,
                "league": lg,
                "market": "moneyline",
                "game": f"{lg}-{i}",
                "selection": "home",
                "line": None,
                "p": 0.70,
                "p_market": 0.55,
                "edge": 15.0,
                "price": 1.90,
                "cutoff": f"{date}T09:00:00Z",
                "tip": f"{date}T23:00:00Z",
                "grade": None,
                "is_fallback": False,
            }
            for lg in LEAGUES
            for i in range(3)
        ]
    }


def _render_pool(date: str) -> dict:
    """``_pool`` plus the fields the renderer reads when it draws a leg."""
    pool = _pool(date)
    for leg in pool[date]:
        leg["home"] = f"Home {leg['league']}{leg['game']}"
        leg["away"] = f"Away {leg['league']}{leg['game']}"
        leg["book"] = "testbook"
    return pool


def _model_tickets(module, date: str) -> int:
    record = module.walk_forward(_pool(date), module.Rule())
    return len(record[0]["cards"]["model"]["tickets"])


def test_model_places_no_ticket_on_or_after_the_retirement_date() -> None:
    m = _autobet()
    assert _model_tickets(m, m.MODEL_RETIRED_FROM) == 0


def test_model_still_places_before_the_retirement_date() -> None:
    m = _autobet()
    before = "2026-12-28"
    assert before < m.MODEL_RETIRED_FROM
    assert _model_tickets(m, before) > 0


def test_the_card_stays_registered_so_its_history_still_renders() -> None:
    m = _autobet()
    assert any(spec.key == "model" for spec in m.CARDS)


def test_the_retirement_date_is_after_every_committed_receipt() -> None:
    """No already-placed ticket may sit on or after the switch.

    A retirement date that predates a committed receipt would silently rewrite
    that receipt the next time the card is composed, which is the one thing the
    forward-only convention exists to prevent.
    """
    m = _autobet()
    log = Path(__file__).resolve().parents[1] / "localdata" / "bullion" / "placed.jsonl"
    dates = [
        row["date"]
        for line in log.read_text().splitlines()
        if line.strip()
        for row in [json.loads(line)]
        if row.get("cards", {}).get("model")
    ]
    assert dates, "no committed MODEL ticket found; the fixture log moved"
    assert max(dates) < m.MODEL_RETIRED_FROM, (
        f"MODEL receipts exist on/after {m.MODEL_RETIRED_FROM}: {sorted(dates)[-3:]}"
    )


def test_a_retired_card_says_retired_instead_of_no_pick() -> None:
    """The retirement must be visible in the daily ticket, not disguised.

    A retired card places nothing, so its freeze lines fall through to the
    generic "no qualifying eligible pick left" fallback. A reader would then
    conclude the card simply had a quiet day — the opposite of the truth, and
    it hides a deliberate, evidence-backed decision behind ordinary wording.
    The history still renders; only the reason for zero tickets changes.
    """
    m = _autobet()
    record = m.walk_forward(_render_pool(m.MODEL_RETIRED_FROM), m.Rule())
    spec = next(s for s in m.CARDS if s.key == "model")
    text = "\n".join(m._card_block(record, m.Rule(), spec))
    assert "RETIRED" in text, text
    assert "no qualifying eligible pick left" not in text, text
    for freeze, _field in m.freezes_for(m.Rule()):
        assert f"{freeze} · retired" in text, f"{freeze} did not report retirement"


def test_a_live_card_still_reports_its_ordinary_reasons() -> None:
    """The retirement wording must not leak onto dates where the card runs."""
    m = _autobet()
    before = "2026-12-28"
    assert before < m.MODEL_RETIRED_FROM
    record = m.walk_forward(_render_pool(before), m.Rule())
    spec = next(s for s in m.CARDS if s.key == "model")
    text = "\n".join(m._card_block(record, m.Rule(), spec))
    assert "RETIRED" not in text, text
    assert "· retired" not in text, text
