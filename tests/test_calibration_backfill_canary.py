"""Round-3 governance canary: a backfill can never silently move the gates.

Charter (``reports/lane_optimisation_round3_2026-12-14.md`` §5): build a
decision on a synthetic store with N live rows; insert 100
``walk_forward_seed`` rows; re-run. Assert exactly one of two acceptable
outcomes — decisions identical, **or** decisions changed AND
``calibration_inputs_hash`` differs AND the change is attributable to a named
gate. A silent decision change with an identical hash is a test failure.

The decision unit here is the calibration-derived gate input set (per-segment
sufficiency / Brier-against-cap / evidence counts) — exactly the fields the
ticket gates consume from calibration. The named gates are the gate reasons
that consume them: ``calibration_not_sufficient_for_accas``,
``brier_above_lane_cap``, ``gate.provisional_cold_start``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion import store as store_module  # noqa: E402
from bullion.models import ActualResult, Game, LEAGUES, Status  # noqa: E402
from bullion.runner import _calibration_book, _write_calibration_sidecar  # noqa: E402
from bullion import runner as runner_module  # noqa: E402
from bullion.store import Store  # noqa: E402
from bullion.tickets import GatePolicy  # noqa: E402

LANE = "nhl"
LEAGUE = LEAGUES[LANE]
SEGMENT = ("nhl", "moneyline", "full_game", "nhl_poisson")
#: After every fixture below, past the 3h result delay.
AS_OF = "2026-12-20T12:00:00Z"
DAY = "2026-12-20"
N_LIVE_GAMES = 40
N_SEED_GAMES = 50  # 50 games x 2 sides = the 100 seeded rows

#: decision field -> the gate reason that consumes it. Both must be named for
#: an attributed change; a changed field with no gate is unattributable.
GATE_FOR_FIELD = {
    "sufficient": "calibration_not_sufficient_for_accas",
    "n": "calibration_not_sufficient_for_accas",
    "brier_above_cap": "brier_above_lane_cap",
    "games_included": "gate.provisional_cold_start",
}


def _game(game_id: str, day: str, home_goals: int, away_goals: int) -> Game:
    return Game(
        game_id=game_id,
        league=LANE,
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home_goals, away_score=away_goals),
    )


def _row(forecast_id: str, game_id: str, day: str, selection: str, p: float) -> dict:
    return {
        "forecast_id": forecast_id,
        "game_id": game_id,
        "league": LANE,
        "market": "moneyline",
        "period": "full_game",
        "source": "nhl_poisson",
        "selection": selection,
        "line": None,
        "raw_probability": p,
        "push_probability": 0.0,
        "observed_day": day,
        "created_utc": f"{day}T22:00:00Z",
    }


def _live_store(tmp_path: Path) -> Store:
    """N live-row fixtures, home side favourite, home side always wins."""
    store = Store(tmp_path / "warehouse.sqlite")
    rows = []
    for i in range(N_LIVE_GAMES):
        day = f"2026-12-{10 + (i % 8):02d}"
        store.upsert_game(_game(f"live-g{i}", day, 4, 2))
        rows.append(_row(f"live-f{i}-home", f"live-g{i}", day, "home", 0.62))
        rows.append(_row(f"live-f{i}-away", f"live-g{i}", day, "away", 0.38))
    store.restore_forecasts(rows, provenance="live")
    return store


def _seed_rows(day: str) -> list[dict]:
    """100 deliberately poisoned seeded rows: 0.99 on the losing side."""
    rows = []
    for i in range(N_SEED_GAMES):
        rows.append(_row(f"seed-f{i}-home", f"seed-g{i}", day, "home", 0.99))
        rows.append(_row(f"seed-f{i}-away", f"seed-g{i}", day, "away", 0.01))
    return rows


def _insert_seeds(store: Store, day: str) -> None:
    """Upsert the 50 poisoned fixtures (away wins over a 0.99 home favourite)."""
    for i in range(N_SEED_GAMES):
        store.upsert_game(_game(f"seed-g{i}", day, 2, 4))
    store.restore_forecasts(_seed_rows(day), provenance="walk_forward_seed")


def _decision(store: Store) -> Dict[str, Any]:
    """The calibration-derived gate inputs, plus the sidecar hash."""
    book = _calibration_book(store, LEAGUE, AS_OF)
    reports = runner_module._reports(
        book, LEAGUE, [], DAY, GatePolicy(), extra_segments=[SEGMENT]
    )
    report = reports[SEGMENT]
    cal_inputs = book.calibration_inputs(DAY) or {}
    sidecar = book.calibration_sidecar(DAY, segments=list(reports.keys()))
    return {
        "decision": {
            "sufficient": bool(report.sufficient),
            "n": int(report.n),
            "brier_above_cap": bool(
                report.brier is not None and report.brier > report.brier_cap
            ),
            "games_included": cal_inputs.get("games_included"),
        },
        "hash": sidecar["calibration_inputs_hash"],
        "sidecar": sidecar,
        "report_brier": report.brier,
    }


def _canary_verdict(before: Dict[str, Any], after: Dict[str, Any]) -> str:
    """The charter's XOR: identical, or changed+attributed. Never silent."""
    changed = sorted(
        key for key, value in before["decision"].items()
        if after["decision"].get(key) != value
    )
    hash_changed = before["hash"] != after["hash"]
    if not changed and not hash_changed:
        return "identical"
    named = {GATE_FOR_FIELD[key] for key in changed if key in GATE_FOR_FIELD}
    if changed and hash_changed and named and len(named) >= 1:
        return f"attributed: {sorted(named)}"
    raise AssertionError(
        "UNACCEPTABLE canary outcome: decision fields "
        f"{changed} changed with hash_changed={hash_changed}; "
        "a silent or unattributed gate change is a test failure"
    )


def test_canary_flagged_change_is_attributed(tmp_path: Path) -> None:
    """Seeded rows that enter calibration change decisions AND hash, named."""
    store = _live_store(tmp_path)
    before = _decision(store)
    _insert_seeds(store, "2026-12-15")
    after = _decision(store)
    verdict = _canary_verdict(before, after)
    assert verdict.startswith("attributed:"), verdict
    # The population record shows the backfill arrived, by provenance.
    seeds = after["sidecar"]["rows_by_provenance"].get("walk_forward_seed", 0)
    assert seeds == 2 * N_SEED_GAMES, after["sidecar"]
    # The poisoned rows moved the measured Brier — the attribution is real.
    assert after["report_brier"] is not None
    assert after["report_brier"] > before["report_brier"]
    store.close()


def test_canary_identical_when_the_filter_excludes_the_seeds(tmp_path: Path) -> None:
    """Round-2 behaviour: with the exclusion on, nothing enters calibration.

    The seeded rows are inserted, the book ignores them, the decision and the
    sidecar hash are byte-stable — the first acceptable canary outcome.
    """
    store = _live_store(tmp_path)
    before = _decision(store)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = False
        _insert_seeds(store, "2026-12-15")
        after = _decision(store)
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    assert _canary_verdict(before, after) == "identical"
    store.close()


def test_canary_raises_on_a_silent_change_with_identical_hash(tmp_path: Path) -> None:
    """The tripwire bites: a decision change without a hash change fails.

    Simulated by poisoning the book's rows DIRECTLY (bypassing the tracked
    inputs): the report moves, the hash does not — exactly the failure mode
    the charter forbids.
    """
    store = _live_store(tmp_path)
    before = _decision(store)
    book = _calibration_book(store, LEAGUE, AS_OF)
    # Poison one segment's scoring rows without touching the tracked inputs.
    for observation in list(book._rows[SEGMENT][:5]):
        book.add(
            SEGMENT, 0.99, 1 - (observation.outcome or 0), observation.result_day,
            observation.game_id, observation.selection,
        )
    after = {
        "decision": {}, "hash": before["hash"], "sidecar": {}, "report_brier": None,
    }
    reports = runner_module._reports(
        book, LEAGUE, [], DAY, GatePolicy(), extra_segments=[SEGMENT]
    )
    report = reports[SEGMENT]
    after["decision"] = {
        "sufficient": bool(report.sufficient),
        "n": int(report.n),
        "brier_above_cap": bool(
            report.brier is not None and report.brier > report.brier_cap
        ),
        "games_included": (book.calibration_inputs(DAY) or {}).get("games_included"),
    }
    after["report_brier"] = report.brier
    with pytest.raises(AssertionError, match="UNACCEPTABLE canary outcome"):
        _canary_verdict(before, after)
    store.close()


def test_sidecar_written_at_freeze_and_write_once(tmp_path: Path) -> None:
    """The freeze writes the sidecar; a second freeze never rewrites it."""
    store = _live_store(tmp_path)
    book = _calibration_book(store, LEAGUE, AS_OF)
    reports = runner_module._reports(
        book, LEAGUE, [], DAY, GatePolicy(), extra_segments=[SEGMENT]
    )
    path = _write_calibration_sidecar(tmp_path, LEAGUE, DAY, book, reports)
    assert path is not None and path.exists()
    payload = __import__("json").loads(path.read_text())
    for field in (
        "total_rows_read", "rows_by_provenance", "rows_by_source",
        "rows_by_market_period", "calibration_inputs_hash",
        "pairs_used", "pairs_used_by_segment",
    ):
        assert field in payload, field
    assert payload["rows_by_provenance"] == {"live": 2 * N_LIVE_GAMES}
    assert payload["rows_by_source"] == {"nhl_poisson": 2 * N_LIVE_GAMES}
    assert payload["rows_by_market_period"] == {"moneyline|full_game": 2 * N_LIVE_GAMES}
    assert payload["total_rows_read"] == 2 * N_LIVE_GAMES
    assert len(payload["calibration_inputs_hash"]) == 64
    # Write-once: a second call returns the same file unchanged.
    first = path.read_bytes()
    again = _write_calibration_sidecar(tmp_path, LEAGUE, DAY, book, reports)
    assert again == path and path.read_bytes() == first
    store.close()


def test_sidecar_is_stamp_free_and_deterministic(tmp_path: Path) -> None:
    """Same warehouse -> byte-identical sidecar (no wall-clock inside)."""
    text = None
    for attempt in range(2):
        store = _live_store(tmp_path / f"run{attempt}")
        book = _calibration_book(store, LEAGUE, AS_OF)
        reports = runner_module._reports(
            book, LEAGUE, [], DAY, GatePolicy(), extra_segments=[SEGMENT]
        )
        payload = book.calibration_sidecar(DAY, segments=list(reports.keys()))
        payload["lane"] = LANE
        payload["day"] = DAY
        serialised = __import__("json").dumps(
            payload, sort_keys=True, separators=(",", ":")
        )
        if text is not None:
            assert serialised == text  # deterministic across stores
        text = serialised
        store.close()


def test_calibration_inputs_counts_are_unchanged_by_the_sidecar_fields(
    tmp_path: Path,
) -> None:
    """record_input's new identity fields never change the published counts."""
    store = _live_store(tmp_path)
    book = _calibration_book(store, LEAGUE, AS_OF)
    inputs = book.calibration_inputs(DAY)
    assert inputs is not None
    assert inputs["games_included"] == N_LIVE_GAMES
    assert inputs["rows_seen"] == 2 * N_LIVE_GAMES
    assert inputs["rows_offered"] == 2 * N_LIVE_GAMES
    assert inputs["rows_push"] == 0
    store.close()
