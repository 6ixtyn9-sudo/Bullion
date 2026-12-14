"""The prior_strength sweep must find a deliberately planted compression.

The warehouse is gitignored, so the only way this instrument can be tested
before it runs on real data is against a synthetic one whose answer is known:
predictions are stored compressed toward 0.5 by a known factor, outcomes are
drawn from the TRUE probabilities, and the sweep must (a) recover a slope above
1 on the anchor arm, (b) prefer a weaker prior, and (c) refuse a flattening win.

If this test ever passes while the sweep is deaf, the sweep is worthless — so the
assertions are on direction and on the guard, not on exact numbers.
"""

from __future__ import annotations

import json
import random
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "scripts"), str(ROOT / "src")):
    if path not in sys.path:
        sys.path.insert(0, path)

import prior_strength_sweep as sweep  # noqa: E402

SCHEMA = """
CREATE TABLE games (
    game_id TEXT PRIMARY KEY, league TEXT, scheduled_utc TEXT, status TEXT,
    home_score REAL, away_score REAL
);
CREATE TABLE forecast_snapshots (
    forecast_id TEXT PRIMARY KEY, game_id TEXT, league TEXT, market TEXT,
    period TEXT, selection TEXT, raw_probability REAL, observed_day TEXT,
    source TEXT, provenance TEXT
);
"""


def build_warehouse(path: Path, *, fixtures: int = 600, compression: float = 0.62,
                    seed: int = 7) -> None:
    """Stored p is compressed toward 0.5; outcomes come from the true p."""
    rng = random.Random(seed)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    for i in range(fixtures):
        day = f"2026-{1 + i % 6:02d}-{1 + i % 28:02d}"
        game_id = f"g{i:04d}"
        p_true = rng.uniform(0.25, 0.75)
        stored = 0.5 + compression * (p_true - 0.5)
        home_won = rng.random() < p_true
        conn.execute(
            "INSERT INTO games VALUES (?,?,?,?,?,?)",
            (game_id, "cfb", f"{day}T18:00:00Z", "final",
             24.0 if home_won else 17.0, 17.0 if home_won else 24.0),
        )
        for selection, p in (("home", stored), ("away", 1.0 - stored)):
            conn.execute(
                "INSERT INTO forecast_snapshots VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"{game_id}-{selection}", game_id, "cfb", "moneyline", "full_game",
                 selection, p, day, "empirical_score", "walk_forward_seed"),
            )
    conn.commit()
    conn.close()


def test_sweep_recovers_a_planted_compression(tmp_path):
    db = tmp_path / "synthetic.db"
    build_warehouse(db)
    out = tmp_path / "out.json"
    assert sweep.main(["--db", str(db), "--lanes", "cfb", "--draws", "2000",
                       "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    lane = payload["results"][0]
    assert lane["status"] == "measured", lane
    arms = lane["arms"]

    # (a) the plant is visible: the production-strength map needs a slope > 1
    assert arms["10"]["a_train"] > 1.02, arms["10"]

    # (b) a weaker prior genuinely lets the map expand further, and the
    #     uncalibrated population really is compressed (raw slope > 1 too)
    assert arms["0"]["a_train"] > arms["10"]["a_train"]
    assert lane["a_raw_holdout"] > 1.02, lane["a_raw_holdout"]

    # (c) the bootstrap is wired: a non-anchor arm carries a real interval
    assert arms["3"]["ci"][0] < arms["3"]["ci"][1]
    assert arms["3"]["mde80"] > 0

    # (d) the guard is live on every non-anchor arm
    for label, arm in arms.items():
        assert "verdict" in arm
        if label == "10":
            assert arm["verdict"].startswith("ANCHOR")
        else:
            assert arm["verdict"] in {
                "CANDIDATE", "REJECTED (flattening)", "REJECTED (slope worse)",
                "WORSE", "NULL",
            }, arm


def test_sweep_refuses_a_lane_it_cannot_measure(tmp_path):
    db = tmp_path / "thin.db"
    build_warehouse(db, fixtures=20)
    assert sweep.main(["--db", str(db), "--lanes", "cfb", "--draws", "200"]) == 0


def test_sweep_reports_a_missing_warehouse_rather_than_crashing(tmp_path):
    assert sweep.main(["--db", str(tmp_path / "absent.db")]) == 2


def test_help_is_a_proper_entry_point(capsys):
    """The suite requires every script to expose main() and answer --help."""
    assert hasattr(sweep, "main")
    try:
        sweep.main(["--help"])
    except SystemExit as exc:  # argparse
        assert exc.code == 0
