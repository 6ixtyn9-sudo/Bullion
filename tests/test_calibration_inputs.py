"""Input accounting is observational and uses unique fixtures, not sides."""
from bullion.calibration import CalibrationBook
from bullion.models import Forecast, LEAGUES
from bullion.runner import _calibration_book
from bullion.store import Store

from .test_regulation_grading import ET_PERIODS, SOCCER, _seed_snapshot

DAY = "2026-11-28"
AS_OF = "2026-11-28T00:00:00Z"
SEGMENT = (SOCCER, "moneyline", "full_game", "dixon_coles")


def _forecast(game, *, market="moneyline", selection="away", line=None):
    return Forecast(game_id=game, league=SOCCER, scheduled_utc="2026-11-25T20:00:00Z",
                    home_name="Home", away_name="Away", market=market, selection=selection,
                    line=line, raw_probability=0.3, source="dixon_coles")


def test_game_counts_do_not_multiply_three_way_sides(tmp_path):
    with Store(tmp_path / "db") as store:
        _seed_snapshot(store, game_id="good", periods=ET_PERIODS, overtime=1)
        _seed_snapshot(store, game_id="bad", periods=(), overtime=1)
        store.record_forecasts([_forecast(g, selection=s) for g in ("good", "bad")
                                for s in ("away", "draw")], "2026-11-25")
        book = _calibration_book(store, LEAGUES[SOCCER], AS_OF)
        report = book.report(SEGMENT, DAY)
        audit = report.to_dict()["calibration_inputs"]
        assert audit == {
            "games_offered": 2, "games_included": 1,
            "games_excluded_no_regulation": 1, "games_excluded_unresolved": 0,
            "games_excluded_push_only": 0, "games_with_unresolved_rows": 0,
            "rows_missing_game_id": 0, "rows_seen": 6, "rows_offered": 3, "rows_no_regulation": 3,
            "rows_unresolved": 0, "rows_push": 0,
        }
        assert audit["rows_offered"] == report.n
        assert audit["games_offered"] == (report.n_games + audit["games_excluded_no_regulation"]
                                            + audit["games_excluded_unresolved"])
        assert book.calibration_inputs(DAY) == audit
        # Earlier day excludes both fixtures; no offered fixture means zero is correct.
        assert book.calibration_inputs("2026-11-25")["games_offered"] == 0


def test_push_and_partial_unresolved_are_not_mislabelled(tmp_path):
    with Store(tmp_path / "db") as store:
        for game in ("mixed", "push", "unresolved", "clean"):
            _seed_snapshot(store, game_id=game, periods=(), overtime=0)
        store.record_forecasts([
            _forecast("mixed", market="total", selection="over", line=2.5),
            _forecast("mixed", market="total", selection="under", line=None),
            _forecast("push", market="total", selection="over", line=3),
            _forecast("unresolved", market="total", selection="over", line=None),
            _forecast("clean", market="total", selection="over", line=2.5),
        ], "2026-11-25")
        book = _calibration_book(store, LEAGUES[SOCCER], AS_OF)
        report = book.report((SOCCER, "total", "full_game", "dixon_coles"), DAY)
        audit = report.to_dict()["calibration_inputs"]
        assert audit["games_offered"] == 4
        assert audit["games_included"] == report.n_games == 2
        assert audit["games_excluded_unresolved"] == 1
        assert audit["games_with_unresolved_rows"] == 2
        assert audit["games_excluded_push_only"] == 1
        assert audit["games_excluded_no_regulation"] == 0
        assert audit["rows_offered"] == report.n == 2
        assert audit["rows_seen"] == (audit["rows_offered"] + audit["rows_unresolved"]
                                       + audit["rows_push"] + audit["rows_no_regulation"])
        assert audit["games_offered"] == (report.n_games + audit["games_excluded_no_regulation"]
                                         + audit["games_excluded_unresolved"]
                                         + audit["games_excluded_push_only"])
        # Four moneyline rows share these fixtures, not four additional games.
        lane = book.calibration_inputs(DAY)
        assert lane["games_offered"] == 4
        assert lane["games_excluded_unresolved"] == lane["games_excluded_push_only"] == 0
        assert lane["games_with_unresolved_rows"] == 2


def test_lane_run_and_receipt_expose_input_counts(tmp_path, monkeypatch):
    from .test_surface_guard import _policy, _probe, _receipt, _run

    run = _run(tmp_path, probe=_probe("moneyline"), monkeypatch=monkeypatch)
    audit = run.diagnostics["calibration_inputs"]
    assert audit["games_offered"] > 0
    assert audit["games_offered"] == sum(audit[key] for key in (
        "games_included", "games_excluded_no_regulation", "games_excluded_unresolved",
        "games_excluded_push_only",
    ))
    receipt = _receipt(tmp_path)
    assert _policy(tmp_path)["surface_resolution"]
    counts = receipt["candidate_pool"][0]["calibration"]["calibration_inputs"]
    assert counts["rows_offered"] == receipt["candidate_pool"][0]["calibration"]["n"]
    assert counts["games_included"] == receipt["candidate_pool"][0]["calibration"]["n_games"]


def test_missing_ids_make_game_counts_unavailable_without_merging_rows():
    book = CalibrationBook(track_inputs=True)
    for game_id, status, outcome in (("known", "scored", 1), ("", "scored", 0),
                                     ("", "no_regulation", None)):
        book.record_input(SEGMENT, "2026-11-25", game_id, status)
        if status == "scored":
            book.add(SEGMENT, 0.5, outcome, "2026-11-25", game_id)
    audit = book.calibration_inputs(DAY, SEGMENT)
    assert audit["rows_missing_game_id"] == 2
    assert audit["rows_seen"] == 3
    assert audit["rows_offered"] == 2
    assert audit["rows_no_regulation"] == 1
    for key in ("games_offered", "games_included", "games_excluded_no_regulation",
                "games_excluded_unresolved", "games_excluded_push_only",
                "games_with_unresolved_rows"):
        assert audit[key] is None
    assert book.calibration_inputs(DAY)["games_offered"] is None
    report = book.report(SEGMENT, DAY)
    assert report.n == 2
    assert report.n_games == 0
    assert "observations_missing_game_id" in report.reasons
    assert report.to_dict()["calibration_inputs"] == audit
    earlier = book.calibration_inputs("2026-11-25", SEGMENT)
    assert earlier["rows_missing_game_id"] == 0
    assert earlier["games_offered"] == 0


def test_store_missing_id_fails_closed_for_lane_and_report(tmp_path):
    with Store(tmp_path / "db") as store:
        _seed_snapshot(store, game_id="", periods=(), overtime=0)
        _seed_snapshot(store, game_id="known", periods=(), overtime=0)
        store.record_forecasts([_forecast("", selection="away"),
                                _forecast("", selection="draw")], "2026-11-25")
        book = _calibration_book(store, LEAGUES[SOCCER], AS_OF)
        lane = book.calibration_inputs(DAY)
        report = book.report(SEGMENT, DAY)
        assert lane["rows_seen"] == 4
        assert lane["rows_missing_game_id"] == 3
        assert lane["games_offered"] is None
        assert report.to_dict()["calibration_inputs"] == lane
        assert report.n == 4
        assert report.n_games == 0
        assert "observations_missing_game_id" in report.reasons
