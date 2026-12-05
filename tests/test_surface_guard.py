"""F13 — a surface that wins on Brier but cannot price the board is demoted.

``ncaa_w`` shipped zero tickets for eight days while the empirical surface had
no usable spread/total evidence: the surface choice was measured on the
moneyline Brier alone, so a surface that structurally lacks a permitted market
silently deleted it. The guard picks a surface by *coverage* when coverage is
what is missing, still exactly one per lane.
"""

from __future__ import annotations

import pytest

from bullion.engines import basketball as bb
from bullion.engines.basketball import BPI_SOURCE, EMPIRICAL_SOURCE, resolve_surface
from bullion.espn import EspnClient, PROBE_SCHEMA
from bullion.models import LEAGUES
from bullion.runner import run_lane
from bullion.store import Store

from .factories import close, event, offer, predictor
from .test_basketball_lanes import _basketball_offers, _seed_nba_calibration

DAY = "2026-11-28"
# Numeric team refs: the predictor payload carries ``$ref`` URLs and the parser
# resolves the trailing segment, so a lexical id would be unresolvable.
HOME = "101"
AWAY = "202"


def _board(*, with_total: bool = True) -> dict:
    return {
        "events": [
            event(
                event_id="e0",
                home=HOME,
                away=AWAY,
                date="2026-11-28T19:30:00Z",
                offers=_basketball_offers() if with_total else [_moneyline_only()],
            )
        ]
    }


def _moneyline_only():
    return offer(moneyline={"home": close(-110), "away": close(-110)})


def _client(*, with_predictor: bool = True) -> EspnClient:
    board = _board()

    def fetch(url: str):
        if "/predictor" in url:
            # No ``teamExpectedPts``: prob-only BPI, exactly the live ncaa
            # payload that has a moneyline and no spread/total at all.
            return predictor(home_ref=HOME, away_ref=AWAY, expected=False)
        if "/summary?event=" in url:
            from .factories import summary

            event_id = url.split("event=")[1].split("&")[0]
            return summary(
                event_id=event_id,
                home=HOME,
                away=AWAY,
                home_score="112",
                away_score="104",
                home_lines=[{"value": 56}, {"value": 56}],
                away_lines=[{"value": 52}, {"value": 52}],
            )
        return board

    return EspnClient(fetch=fetch)


def _probe(*markets: str, league: str = "nba") -> dict:
    market = {"event_coverage": 0.9, "sample_size": 24, "status": "ok"}
    return {
        "schema_version": PROBE_SCHEMA,
        "mode": "live",
        "captured_utc": "2026-11-28T06:00:00Z",
        "leagues": {
            league: {
                "captured_utc": "2026-11-28T06:00:00Z",
                "coverage": {
                    "named_book_pre_tip": {name: dict(market) for name in markets}
                },
            }
        },
    }


def _receipt(tmp_path, league: str = "nba") -> dict:
    import json

    for name in (f"auto_tickets_{DAY}_decision.json", f"auto_tickets_{DAY}_no_bet.json"):
        path = tmp_path / league / name
        if path.exists():
            return json.loads(path.read_text())
    raise AssertionError("nothing was frozen")


def _policy(tmp_path, league: str = "nba") -> dict:
    return _receipt(tmp_path, league)["selection_policy"]


def _run(tmp_path, *, probe, monkeypatch, prefer=BPI_SOURCE, league="nba", predictor_ok=True):
    monkeypatch.setattr(bb, "resolve_surface", lambda _brier, **_kw: prefer)
    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        return run_lane(
            league=LEAGUES[league],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=_client(with_predictor=predictor_ok),
            as_of_utc="2026-11-28T19:15:00Z",
            probe_report=probe,
        )


# ---------------------------------------------------------------------------
# T7.1 — the Brier winner is demoted when it cannot price a permitted market
# ---------------------------------------------------------------------------


def test_a_brier_winner_missing_a_permitted_market_is_demoted(tmp_path, monkeypatch):
    """BPI wins the moneyline Brier but has no total market at all."""
    run = _run(tmp_path, probe=_probe("moneyline", "total"), monkeypatch=monkeypatch)
    gap = next(g for g in run.gaps if g.field == "surface.market_coverage")
    assert "['total']" in gap.reason
    policy = _policy(tmp_path)
    assert policy["surface_resolution"] == f"coverage_demoted_{EMPIRICAL_SOURCE}"
    assert policy["ticket_markets"] == ["moneyline", "total"]
    pool = _receipt(tmp_path)["candidate_pool"]
    assert pool, "the demoted surface must still price the board"
    assert {row["source"] for row in pool} == {EMPIRICAL_SOURCE}
    assert {row["market"] for row in pool} == {"moneyline", "total"}


def test_exactly_one_surface_survives_the_demotion(tmp_path, monkeypatch):
    """No mixed ticket: the demotion is a swap, not an addition."""
    run = _run(tmp_path, probe=_probe("moneyline", "total"), monkeypatch=monkeypatch)
    assert _policy(tmp_path)["surface_resolution"] == f"coverage_demoted_{EMPIRICAL_SOURCE}"
    assert {row["source"] for row in _receipt(tmp_path)["candidate_pool"]} == {EMPIRICAL_SOURCE}
    assert list(run.ticket_markets) == ["moneyline", "total"]
    # Every ticket leg that was built came from that one surface.
    for ticket in _receipt(tmp_path).get("accas") or []:
        for leg in ticket["legs"]:
            assert leg["source"] == EMPIRICAL_SOURCE


def test_a_covering_winner_is_kept(tmp_path, monkeypatch):
    """When the winner covers every permitted market, nothing is demoted."""
    run = _run(tmp_path, probe=_probe("moneyline"), monkeypatch=monkeypatch)
    assert not any(g.field == "surface.market_coverage" for g in run.gaps)
    policy = _policy(tmp_path)
    assert policy["surface_resolution"] == BPI_SOURCE
    assert {row["source"] for row in _receipt(tmp_path)["candidate_pool"]} == {BPI_SOURCE}


def test_the_gap_names_the_surface_that_won_on_coverage(tmp_path, monkeypatch):
    run = _run(tmp_path, probe=_probe("moneyline", "total"), monkeypatch=monkeypatch)
    gap = next(g for g in run.gaps if g.field == "surface.market_coverage")
    assert BPI_SOURCE in gap.reason and EMPIRICAL_SOURCE in gap.reason
    assert _policy(tmp_path)["surface_resolution"] == f"coverage_demoted_{EMPIRICAL_SOURCE}"


def test_an_empirical_winner_that_covers_the_board_is_never_demoted_to_bpi(
    tmp_path, monkeypatch
):
    """The guard protects coverage, not one vendor: a covering winner stays."""
    _run(
        tmp_path,
        probe=_probe("moneyline", "total"),
        monkeypatch=monkeypatch,
        prefer=EMPIRICAL_SOURCE,
    )
    assert _policy(tmp_path)["surface_resolution"] == EMPIRICAL_SOURCE


def test_demotion_never_happens_when_nothing_is_permitted(tmp_path, monkeypatch):
    """A research-only lane has no markets to cover, so there is nothing to fix."""
    monkeypatch.setattr(bb, "resolve_surface", lambda _brier, **_kw: BPI_SOURCE)
    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        run = run_lane(
            league=LEAGUES["nba"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=_client(),
            as_of_utc="2026-11-28T19:15:00Z",
        )
    assert not any(g.field == "surface.market_coverage" for g in run.gaps)
    assert list(run.ticket_markets) == []
    assert _policy(tmp_path)["surface_resolution"] in {
        "no_surface_evidence",
        BPI_SOURCE,
        EMPIRICAL_SOURCE,
    }


def test_every_permitted_market_is_priced_after_the_demotion(tmp_path, monkeypatch):
    """The permitted board is covered in full — no market is silently dropped."""
    run = _run(tmp_path, probe=_probe("moneyline", "total", "spread"), monkeypatch=monkeypatch)
    policy = _policy(tmp_path)
    assert {row["market"] for row in _receipt(tmp_path)["candidate_pool"]} == {
        "moneyline",
        "spread",
        "total",
    }
    assert policy["ticket_markets"] == ["moneyline", "spread", "total"]
    assert run.status in {"frozen_ticket", "frozen_no_bet"}


# ---------------------------------------------------------------------------
# T7.2 — resolve_surface itself is unchanged
# ---------------------------------------------------------------------------


def test_resolve_surface_still_needs_both_sides_and_a_real_gap():
    assert resolve_surface({BPI_SOURCE: 0.18, EMPIRICAL_SOURCE: 0.21}) == BPI_SOURCE
    assert resolve_surface({BPI_SOURCE: 0.21, EMPIRICAL_SOURCE: 0.18}) == EMPIRICAL_SOURCE
    assert resolve_surface({BPI_SOURCE: 0.20, EMPIRICAL_SOURCE: 0.201}) is None
    assert resolve_surface({BPI_SOURCE: 0.18}) is None
    assert resolve_surface({}) is None


# ---------------------------------------------------------------------------
# T7.3 — the anchored-sigma stamp lands on the receipt
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("league,anchored", [("ncaa_m", True), ("nba", False)])
def test_the_sigma_model_stamp_is_written_for_anchored_lanes(tmp_path, monkeypatch, league, anchored):
    monkeypatch.setattr(bb, "resolve_surface", lambda _brier, **_kw: EMPIRICAL_SOURCE)
    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        run_lane(
            league=LEAGUES[league],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=_client(),
            as_of_utc="2026-11-28T19:15:00Z",
            probe_report=_probe("moneyline", "spread", "total", league=league),
        )
    policy = _policy(tmp_path, league)
    if anchored:
        assert policy["sigma_model"] == "anchored_orthogonal"
    else:
        assert "sigma_model" not in policy


def _forecast(source, *, game='e0', market='spread', selection='home', line=-2.5, period='full_game'):
    from bullion.models import Forecast

    return Forecast(
        game_id=game, league='nba', scheduled_utc='2026-11-28T19:30:00Z',
        home_name='Home', away_name='Away', market=market, selection=selection,
        line=line, period=period, raw_probability=0.6, source=source,
    )


def test_unresolved_surface_excludes_all_claimants_before_scoring():
    from bullion.runner import _exclude_ambiguous_surface_forecasts

    rows = [
        _forecast(EMPIRICAL_SOURCE), _forecast(BPI_SOURCE),
        _forecast(EMPIRICAL_SOURCE, selection='away'),
        _forecast(EMPIRICAL_SOURCE, line=-3.5),
        _forecast(BPI_SOURCE, game='e1'),
        _forecast(EMPIRICAL_SOURCE, period='first_half'),
        _forecast(EMPIRICAL_SOURCE, market='total', selection='over', line=210.5),
    ]
    kept, count = _exclude_ambiguous_surface_forecasts(rows)
    assert count == 1
    assert kept == rows[2:]
    assert _exclude_ambiguous_surface_forecasts(list(reversed(rows)))[1] == 1
    # Repeated rows from one source alone do not create cross-source ambiguity.
    assert _exclude_ambiguous_surface_forecasts([rows[0], rows[0]]) == ([rows[0], rows[0]], 0)
    assert _exclude_ambiguous_surface_forecasts([]) == ([], 0)


def test_no_surface_evidence_excludes_duplicates_in_actual_frozen_pool(tmp_path, monkeypatch):
    import bullion.runner as runner

    forecasts = [
        _forecast(EMPIRICAL_SOURCE), _forecast(BPI_SOURCE),
        _forecast(EMPIRICAL_SOURCE, market='total', selection='over', line=220.5),
    ]
    monkeypatch.setattr(runner, '_forecasts_for_game', lambda *args, **kwargs: forecasts)
    # No historical ML evidence: the fail-closed guard still applies.
    original_reports = runner._reports

    def no_surface_history(*args, **kwargs):
        if kwargs.get('extra_segments'):
            from types import SimpleNamespace

            return {segment: SimpleNamespace(brier=None) for segment in kwargs['extra_segments']}
        return original_reports(*args, **kwargs)

    monkeypatch.setattr(runner, '_reports', no_surface_history)
    run = _run(tmp_path, probe=_probe('spread', 'total'), monkeypatch=monkeypatch, prefer=None)
    receipt = _receipt(tmp_path)
    assert receipt['selection_policy']['surface_resolution'] == 'no_surface_evidence'
    assert [(r['market'], r['source']) for r in receipt['candidate_pool']] == [
        ('total', EMPIRICAL_SOURCE)
    ]
    assert any(g.field == 'surface.ambiguous_wager' and '1 wager identities' in g.reason
               for g in run.gaps)
    assert run.candidate_pool == 1


def test_unpermitted_moneyline_history_resolves_surface_without_admitting_moneyline(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import bullion.runner as runner

    forecasts = [
        _forecast(EMPIRICAL_SOURCE), _forecast(BPI_SOURCE),
        _forecast(EMPIRICAL_SOURCE, market="total", selection="over", line=220.5),
    ]
    monkeypatch.setattr(runner, "_forecasts_for_game", lambda *args, **kwargs: forecasts)
    original_reports = runner._reports
    seen = []

    def reports_with_history(*args, **kwargs):
        segments = kwargs.get("extra_segments", ())
        if segments:
            seen.extend(segments)
            return {
                segment: SimpleNamespace(brier=0.18 if segment[3] == EMPIRICAL_SOURCE else 0.22)
                for segment in segments
            }
        return original_reports(*args, **kwargs)

    monkeypatch.setattr(runner, "_reports", reports_with_history)
    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        run = run_lane(
            league=LEAGUES["nba"], day=DAY, store=store, localdata=tmp_path,
            client=_client(), as_of_utc="2026-11-28T19:15:00Z",
            probe_report=_probe("spread", "total"),
        )
    receipt = _receipt(tmp_path)
    assert {s[3] for s in seen} == {EMPIRICAL_SOURCE, BPI_SOURCE}
    assert all(s[1:3] == ("moneyline", "full_game") for s in seen)
    assert receipt["selection_policy"]["surface_resolution"] == EMPIRICAL_SOURCE
    assert set(receipt["selection_policy"]["ticket_markets"]) == {"spread", "total"}
    assert receipt["candidate_pool"]
    assert {r["market"] for r in receipt["candidate_pool"]} <= {"spread", "total"}
    assert {r["source"] for r in receipt["candidate_pool"]} == {EMPIRICAL_SOURCE}
    assert not any(g.field == "surface.ambiguous_wager" for g in run.gaps)


def test_research_moneyline_reports_use_ncaa_history_without_today_moneyline():
    from bullion.runner import _reports

    calls = []

    class Book:
        def report(self, segment, day, **kwargs):
            calls.append((segment, day, kwargs))
            return segment

    league = LEAGUES["ncaa_m"]
    segments = [
        (league.key, "moneyline", "full_game", EMPIRICAL_SOURCE),
        (league.key, "moneyline", "full_game", BPI_SOURCE),
    ]
    reports = _reports(Book(), league, [], DAY, extra_segments=segments)
    assert set(reports) == set(segments)
    assert all(day == DAY and kwargs["cap_vs_base_rate"] for _, day, kwargs in calls)


def test_surface_election_brier_inputs_are_frozen(tmp_path, monkeypatch):
    import bullion.runner as runner

    original = runner._reports
    seen = {}

    def reports_with_history(*args, **kwargs):
        from types import SimpleNamespace

        segments = kwargs.get("extra_segments", ())
        if segments:
            return {segment: SimpleNamespace(brier=0.18 if segment[3] == EMPIRICAL_SOURCE
                                             else None) for segment in segments}
        return original(*args, **kwargs)

    def elect(scores):
        seen.update(scores)
        return EMPIRICAL_SOURCE

    monkeypatch.setattr(runner, "_reports", reports_with_history)
    monkeypatch.setattr(bb, "resolve_surface", elect)
    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        run_lane(
            league=LEAGUES["nba"], day=DAY, store=store, localdata=tmp_path,
            client=_client(), as_of_utc="2026-11-28T19:15:00Z",
            probe_report=_probe("spread", "total"),
        )
    assert seen == {EMPIRICAL_SOURCE: 0.18, BPI_SOURCE: None}
    assert _policy(tmp_path)["surface_election_brier_by_source"] == seen
