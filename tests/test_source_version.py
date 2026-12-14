"""Engine generation fingerprints and the re-seed path.

Pins the properties that make a model change visible instead of silent: the
fingerprint derives from the engine's own bytes, the seeder stamps it, a
generation change retires and replays the SAME family (never live rows, never
a different family), the re-run is idempotent, and the change is recorded.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from bullion import source_version
from bullion.models import ActualResult, Forecast, Game, Status
from bullion.source_version import certify_lane_sources, fingerprint_files, lane_fingerprint
from bullion.store import Store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def backfill():
    spec = importlib.util.spec_from_file_location(
        "bullion_backfill", ROOT / "scripts" / "backfill.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _final(game_id: str, day_utc: str, home: str, away: str, league: str = "cfb") -> Game:
    return Game(
        game_id=game_id,
        league=league,
        season="2026",
        home_team_id=home,
        away_team_id=away,
        home_name=f"Home {home}",
        away_name=f"Away {away}",
        scheduled_utc=day_utc,
        status=Status.FINAL,
        actual=ActualResult(home_score=31, away_score=20),
    )


def _seed_cfb_history(store: Store) -> list:
    """15 priors across three days + 3 finals on the scored day 2026-10-04."""
    games, index = [], 0
    for day in ("2026-10-01", "2026-10-02", "2026-10-03"):
        for _ in range(5):
            games.append(
                _final(f"g{index:03d}", f"{day}T18:00:00Z", str(100 + index), str(200 + index))
            )
            index += 1
    for _ in range(3):
        games.append(
            _final(f"g{index:03d}", "2026-10-04T18:00:00Z", str(100 + index), str(200 + index))
        )
        index += 1
    for game in games:
        store.upsert_game(game)
    return games


def _seeded_rows(store: Store):
    return [
        dict(row)
        for row in store.conn.execute(
            "SELECT * FROM forecast_snapshots WHERE provenance='walk_forward_seed'"
        ).fetchall()
    ]


# -- fingerprint derivation ---------------------------------------------------


def test_fingerprint_is_stable_and_derives_from_module_bytes():
    """Same bytes -> same fingerprint; one changed byte -> a new generation."""
    engine = ROOT / "src" / "bullion" / "engines" / "nhl.py"
    first = fingerprint_files([engine], "nhl_poisson")
    assert first == fingerprint_files([engine], "nhl_poisson")
    assert len(first) == 12
    tweaked = ROOT / "src" / "bullion" / "engines" / "nhl.py"
    original = tweaked.read_bytes()
    try:
        tweaked.write_bytes(original + b"\n# generation probe\n")
        moved = fingerprint_files([tweaked], "nhl_poisson")
        assert moved != first, "a change to the engine module must move the fingerprint"
    finally:
        tweaked.write_bytes(original)


def test_lane_fingerprint_covers_feature_modules_not_only_engines():
    """A features change is a model change (RT1-7): the fingerprint must see it."""
    from bullion.models import Sport

    files = source_version._LANE_FILES[Sport.BASKETBALL]
    assert "basketball_features.py" in files, (
        "basketball priors live in the features module; hashing engines only "
        "would leave the f0f1bec defect class open one door over"
    )


def test_shared_family_name_does_not_share_a_generation(tmp_path):
    """nba and nfl both say 'empirical_score'; their generations must differ."""
    nba = lane_fingerprint("nba")
    nfl = lane_fingerprint("nfl")
    assert nba != nfl
    assert source_version.lane_family("nba") == source_version.lane_family("nfl") == "empirical_score"


def test_unknown_lane_raises():
    with pytest.raises(ValueError):
        lane_fingerprint("not_a_lane")


# -- seeder integration --------------------------------------------------------


def test_seeder_stamps_the_generation_and_keeps_live_rows_null(backfill, tmp_path):
    with Store(tmp_path / "s.sqlite") as store:
        games = _seed_cfb_history(store)
        live_game = games[-1]
        store.record_forecasts(
            [
                Forecast(
                    game_id=live_game.game_id,
                    league="cfb",
                    scheduled_utc=live_game.scheduled_utc,
                    home_name=live_game.home_name,
                    away_name=live_game.away_name,
                    market="moneyline",
                    selection="home",
                    raw_probability=0.9,
                    source="empirical_score",
                )
            ],
            observed_day="2026-10-04",
        )
        summary = backfill.seed_walk_forward_ml(store, leagues=("cfb",))
        assert summary["lanes"]["cfb"]["inserted"] == 4, "the live game stays excluded"
        current = lane_fingerprint("cfb")
        for row in _seeded_rows(store):
            assert row["source_version"] == current, "seed rows carry their generation"
        live_rows = [
            dict(row)
            for row in store.conn.execute(
                "SELECT * FROM forecast_snapshots WHERE provenance='live'"
            ).fetchall()
        ]
        assert live_rows and all(row["source_version"] is None for row in live_rows)


def test_generation_change_retires_replays_and_records(backfill, tmp_path):
    """A model change must retire the stale generation, replay, and say so.

    Simulated by pointing the fingerprint at a new value: the next seed pass
    retires the old generation of the SAME family, re-seeds the day under the
    current one, leaves live rows untouched, and writes the explicit record.
    A warm re-run after that retires nothing and inserts nothing.
    """
    with Store(tmp_path / "s.sqlite") as store:
        _seed_cfb_history(store)
        assert backfill.seed_walk_forward_ml(store, leagues=("cfb",))["lanes"]["cfb"]["inserted"] == 6
        first_generation = {row["source_version"] for row in _seeded_rows(store)}
        assert len(first_generation) == 1

        record_path = tmp_path / "cfb" / "seed_reseed_record.json"
        monkey_old = lane_fingerprint("cfb")

        def bumped(lane):
            return f"bumped{lane}"[:12] if lane == "cfb" else monkey_old

        original = source_version.lane_fingerprint
        source_version.lane_fingerprint = bumped
        try:
            second = backfill.seed_walk_forward_ml(
                store, leagues=("cfb",), localdata=tmp_path
            )
            lane = second["lanes"]["cfb"]
            assert lane["reseed"]["retired"] == 6, "the stale generation must be retired"
            assert lane["inserted"] == 6, "the day must be replayed under the new generation"
            # Warm re-run under the SAME generation: nothing to retire, nothing
            # to insert.
            warm = backfill.seed_walk_forward_ml(store, leagues=("cfb",))
            assert warm["lanes"]["cfb"]["inserted"] == 0
            assert warm["lanes"]["cfb"].get("reseed") is None
        finally:
            source_version.lane_fingerprint = original

        rows = _seeded_rows(store)
        assert {row["source_version"] for row in rows} == {"bumpedcfb"}
        assert {row["source"] for row in rows} == {"empirical_score"}, (
            "the family tag never moves, so the calibration segment stays unified"
        )
        record = json.loads(record_path.read_text())
        assert record["events"][-1]["retired_rows"] == 6
        assert record["events"][-1]["to_generation"] == "bumpedcfb"


def test_retirement_never_touches_live_rows_or_other_families(backfill, tmp_path):
    """The delete filters provenance AND family: live rows and renamed tags survive."""
    with Store(tmp_path / "s.sqlite") as store:
        _seed_cfb_history(store)
        backfill.seed_walk_forward_ml(store, leagues=("cfb",))
        store.conn.execute(
            "UPDATE forecast_snapshots SET source='empirical_score_v0',"
            " forecast_id='legacy-'||forecast_id WHERE provenance='walk_forward_seed'"
        )
        store.conn.commit()
        store.record_forecasts(
            [
                Forecast(
                    game_id="g000",
                    league="cfb",
                    scheduled_utc="2026-10-04T18:00:00Z",
                    home_name="Home 100",
                    away_name="Away 200",
                    market="moneyline",
                    selection="home",
                    raw_probability=0.9,
                    source="empirical_score",
                )
            ],
            observed_day="2026-10-04",
        )
        backfill.seed_walk_forward_ml(store, leagues=("cfb",))
        # The v0 family is a DIFFERENT family: it coexists, untouched.
        families = {row["source"] for row in _seeded_rows(store)}
        assert families == {"empirical_score", "empirical_score_v0"}
        rows = {
            (row["game_id"], row["selection"]): dict(row)
            for row in store.conn.execute("SELECT * FROM forecast_snapshots").fetchall()
        }
        live = rows[("g000", "home")]
        assert live["provenance"] == "live" and live["raw_probability"] == 0.9


def test_certifier_verdicts(backfill, tmp_path):
    with Store(tmp_path / "s.sqlite") as store:
        _seed_cfb_history(store)
        assert certify_lane_sources(store, "cfb")["verdict"] == "empty"

        backfill.seed_walk_forward_ml(store, leagues=("cfb",))
        cert = certify_lane_sources(store, "cfb")
        assert cert["verdict"] == "single"
        assert cert["generations"] == {lane_fingerprint("cfb"): 6}
        assert cert["live_rows"] == 0

        # A same-family legacy row next to the current generation -> mixed.
        store.conn.execute(
            "INSERT INTO forecast_snapshots (forecast_id, game_id, league, market,"
            " period, source, selection, line, raw_probability, push_probability,"
            " observed_day, created_utc, provenance, source_version)"
            " VALUES ('legacy-cert', 'g000', 'cfb', 'moneyline', 'full_game',"
            " 'empirical_score', 'home', NULL, 0.5, 0.0, '2026-10-04',"
            " '2026-10-04T00:00:00Z', 'walk_forward_seed', '(legacy)')"
        )
        store.conn.commit()
        assert certify_lane_sources(store, "cfb")["verdict"] == "mixed"

        # Everything moved off the current fingerprint -> stale.
        store.conn.execute(
            "UPDATE forecast_snapshots SET source_version='oldgen00000'"
            " WHERE provenance='walk_forward_seed' AND source='empirical_score'"
        )
        store.conn.commit()
        assert certify_lane_sources(store, "cfb")["verdict"] == "stale"


def test_certifier_absent_warehouse_is_reported_not_raised(capsys):
    """The CLI answers an absent warehouse honestly instead of crashing."""
    import sys

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "scripts"))
    from verify_source_generations import main as cert_main

    assert cert_main(["--db", str(ROOT / "localdata" / "definitely-absent.db"), "--league", "cfb"]) == 0
    assert "warehouse absent" in capsys.readouterr().out
