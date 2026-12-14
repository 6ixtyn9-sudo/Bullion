"""NHL overtime diagnosis instrument: classification, shares, draw mass.

Offline: synthetic games rows only.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from scripts.nhl_ot_audit import audit, poisson_draw_mass  # noqa: E402


def _insert(db_path: Path, rows) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL DEFAULT '',
            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
            home_name TEXT NOT NULL, away_name TEXT NOT NULL,
            scheduled_utc TEXT NOT NULL, status TEXT NOT NULL,
            neutral_site INTEGER NOT NULL DEFAULT 0, venue TEXT NOT NULL DEFAULT '',
            home_score REAL, away_score REAL,
            overtime_periods INTEGER NOT NULL DEFAULT 0,
            periods_json TEXT NOT NULL DEFAULT '[]',
            box_json TEXT, updated_utc TEXT NOT NULL DEFAULT ''
        )
        """
    )
    for game_id, otp, periods, home, away in rows:
        conn.execute(
            """
            INSERT INTO games (game_id, league, season, home_team_id, away_team_id,
                               home_name, away_name, scheduled_utc, status,
                               home_score, away_score, overtime_periods, periods_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (game_id, "nhl", "2026", "10", "20", "H", "A",
             "2026-12-01T00:00:00Z", "final", home, away, otp, periods),
        )
    conn.commit()
    conn.close()


def test_poisson_draw_mass_is_between_zero_and_one_and_falls_with_scoring():
    low = poisson_draw_mass(2.0)
    high = poisson_draw_mass(6.0)
    assert 0.0 < low <= 0.25
    assert low > high  # more scoring, fewer draws
    assert poisson_draw_mass(0.0) == 0.0


def test_classification_shares_and_exclusions(tmp_path):
    db_path = tmp_path / "warehouse.sqlite"
    _insert(
        db_path,
        [
            ("reg1", 0, "[[1,0],[0,1],[2,0]]", 3, 1),   # regulation, home win
            ("reg2", 0, "[[1,1],[0,2],[1,0]]", 2, 3),   # regulation, away win
            ("ot1", 1, "[[1,1],[2,0],[0,1],[1,0]]", 4, 2),  # OT, home win
            ("ot2", 1, "[[2,2],[0,0],[1,1],[0,1]]", 3, 4),  # OT, away win
            ("so1", 2, "[[1,1],[0,0],[2,2],[0,0],[0,1]]", 3, 4),  # OT+SO, away win
            ("gap1", 0, "[]", 2, 1),                    # no breakdown: excluded
        ],
    )
    report = audit(db_path, "nhl")
    assert report["finals"] == 6
    assert report["classified_with_periods"] == 5
    assert report["missing_periods_excluded"] == 1
    assert report["ot_decided"] == 3
    assert report["ot_decided_in_shootout"] == 1
    assert report["regulation_decided"] == 2
    assert report["observed_ot_share"] == pytest.approx(3 / 5)
    assert report["observed_ot_home_win_share"] == pytest.approx(1 / 3)
    assert report["engine_prior_ot_home_win_share"] == 0.52
    season = report["by_season"]["2026"]
    assert season["classified"] == 5 and season["ot"] == 3
    assert json.dumps(report)


def test_empty_warehouse_reports_no_rows(tmp_path):
    db_path = tmp_path / "empty.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE games (game_id TEXT PRIMARY KEY, league TEXT, season TEXT DEFAULT '',"
        " home_team_id TEXT, away_team_id TEXT, home_name TEXT, away_name TEXT,"
        " scheduled_utc TEXT, status TEXT, neutral_site INTEGER DEFAULT 0,"
        " venue TEXT DEFAULT '', home_score REAL, away_score REAL,"
        " overtime_periods INTEGER DEFAULT 0, periods_json TEXT DEFAULT '[]',"
        " box_json TEXT, updated_utc TEXT DEFAULT '')"
    )
    conn.commit()
    conn.close()
    report = audit(db_path, "nhl")
    assert report["finals"] == 0
    assert report["observed_ot_share"] is None
