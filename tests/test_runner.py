"""Runner integration on synthetic ESPN payloads (no network, labelled synthetic)."""

from __future__ import annotations

import json
import sqlite3

import pytest

import bullion.runner as runner_module
from bullion.espn import EspnClient
from bullion.models import (
    LEAGUES,
    ActualResult,
    BookQuote,
    Forecast,
    Game,
    Status,
    sast_day,
)
from bullion.runner import _refresh_recent_finals, run_lane
from bullion.store import Store

from .factories import close, event, offer, summary

DAY = "2026-11-28"
# The nhl lane now freezes 2.75h before the first tip (23:15 SAST delivery), so
# a 19:00Z tip takes the 15:15Z scan rather than the 17:15Z one.
CUTOFF_SAST = "2026-11-28T15:15:00Z"


def _offers() -> list:
    return [
        offer(
            moneyline={"home": close(-110), "away": close(-110)},
            spread={"home": close(-155, "-1.5"), "away": close(135, "+1.5")},
            total={"over": close(-110, "o6.5"), "under": close(-110, "u6.5")},
        )
    ]


def _scoreboard() -> dict:
    events = [
        event(
            event_id=f"e{index}",
            home="h1",
            away="a1",
            home_name="Home Club",
            away_name="Away Club",
            date=f"2026-11-28T{18 + index}:00:00Z",
            offers=_offers(),
        )
        for index in range(4)
    ]
    events.append(
        event(
            event_id="final1",
            home="h1",
            away="a1",
            date="2026-11-28T08:00:00Z",
            state="post",
            home_score="4",
            away_score="1",
            offers=[],
        )
    )
    return {"events": events}


def _bare_scoreboard() -> dict:
    """Scoreboard with the odds array present but empty (the live 2026-11-26 case)."""
    board = _scoreboard()
    for item in board["events"]:
        item["competitions"][0]["odds"] = []
    return board


def _pre_summary(event_id: str) -> dict:
    return {
        "header": {
            "competitions": [
                {
                    "status": {"type": {"state": "pre"}},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "id": "h1",
                            "team": {"id": "h1", "displayName": "Home Club"},
                        },
                        {
                            "homeAway": "away",
                            "id": "a1",
                            "team": {"id": "a1", "displayName": "Away Club"},
                        },
                    ],
                }
            ]
        },
        "pickcenter": [
            {
                "provider": {"displayName": "DraftKings"},
                "moneyline": {"home": close(-110), "away": close(-110)},
                "total": {
                    "over": close(-110, "o6.5"),
                    "under": close(-110, "u6.5"),
                },
            }
        ],
    }


class FakeEspn:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, url: str):
        self.calls.append(url)
        if "/summary?event=" in url:
            return summary(event_id="final1", home="h1", away="a1", home_score="4", away_score="1")
        return _scoreboard()


class PickcenterOnlyEspn(FakeEspn):
    """No scoreboard odds; quotes only exist in the summary pickcenter."""

    def __call__(self, url: str):
        self.calls.append(url)
        if "/summary?event=" in url:
            event_id = url.split("event=")[1].split("&")[0]
            if event_id == "final1":
                return summary(
                    event_id="final1", home="h1", away="a1", home_score="4", away_score="1"
                )
            return _pre_summary(event_id)
        return _bare_scoreboard()


def _seed_history(store: Store) -> None:
    """40 settled pre-tip forecasts so the calibration segment is sufficient."""
    for index in range(40):
        day = f"2026-10-{(index % 28) + 1:02d}"
        game = Game(
            game_id=f"past{index}",
            league="nhl",
            season="2026",
            home_team_id="h1",
            away_team_id="a1",
            home_name="Home Club",
            away_name="Away Club",
            scheduled_utc=f"{day}T18:00:00Z",
            status=Status.FINAL,
            actual=ActualResult(home_score=4, away_score=1),
        )
        store.upsert_game(game)
        forecast = Forecast(
            game_id=game.game_id,
            league="nhl",
            scheduled_utc=game.scheduled_utc,
            home_name=game.home_name,
            away_name=game.away_name,
            market="moneyline",
            selection="home",
            raw_probability=0.62,
            source="nhl_poisson",
        )
        store.record_forecasts([forecast], sast_day(game.scheduled_utc))


def _probe_report(coverage: float = 0.8) -> dict:
    return {
        "schema_version": "bullion.espn_probe",
        "mode": "live",
        "captured_utc": "2026-11-28T06:00:00Z",
        "leagues": {
            "nhl": {
                "coverage": {
                    "named_book_pre_tip": {
                        "moneyline": {
                            "event_coverage": coverage,
                            "sample_size": 8,
                            "status": "ok",
                        },
                        "total": {
                            "event_coverage": coverage,
                            "sample_size": 8,
                            "status": "ok",
                        },
                        "spread": {
                            "event_coverage": coverage,
                            "sample_size": 8,
                            "status": "ok",
                        },
                    }
                }
            }
        },
    }


def test_lane_without_probe_stays_research_only_and_freezes_no_ticket(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
        )
    assert run.status == "frozen_no_bet"
    assert "espn_probe_evidence_missing" in run.reason
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").exists()
    coverage = json.loads((tmp_path / "_coverage" / f"nhl_{DAY}.json").read_text())
    assert coverage["run"]["ticket_markets"] == []
    assert coverage["run"]["games"] == 5


def _run_with_probe(tmp_path, **kwargs):
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        return run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
            **kwargs,
        )


def _frozen_policy(tmp_path):
    path = tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json"
    if not path.exists():
        path = tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json"
    return json.loads(path.read_text())["selection_policy"]


def test_default_selection_policy_is_option_1(tmp_path):
    """Option 1 shape and Option A tripwire are the defaults a lane freezes."""
    _run_with_probe(tmp_path)
    policy = _frozen_policy(tmp_path)
    assert policy["ranking_metric"] == "kelly_log_growth"
    assert policy["min_legs"] == 2 and policy["max_legs"] == 3
    assert policy["requested_legs"] == 3
    assert policy["limit"] == 3
    # No floor on the combined price: the hand-fit 3.30 band suppressed the
    # short-priced pairs that actually won. The cap stays.
    assert policy["min_combined_odds"] is None and policy["max_combined_odds"] == 5.00
    assert policy["min_leg_odds"] == 1.20 and policy["max_leg_odds"] == 3.00
    assert policy["max_claimed_edge"] == 0.15
    assert policy["edge_flag_threshold"] == 0.10
    assert policy["prior_roi_scope"] == "per_market"
    assert policy["forbid_alt_line_reuse"] is True
    assert policy["forbid_conflicting_game_sides"] is True
    assert policy["require_disjoint_games"] is True
    assert policy["stake_units_per_acca"] == 1.0


def test_pinned_legs_and_blend_reproduce_the_legacy_contract(tmp_path):
    _run_with_probe(tmp_path, legs=2, ranking_metric="probability_price_blend")
    policy = _frozen_policy(tmp_path)
    assert policy["requested_legs"] == 2
    assert policy["min_legs"] == 2 and policy["max_legs"] == 2
    assert policy["ranking_metric"] == "probability_price_blend"


def test_lane_rejects_an_impossible_shape(tmp_path):
    with pytest.raises(ValueError):
        _run_with_probe(tmp_path, min_legs=1, max_legs=3)
    with pytest.raises(ValueError):
        _run_with_probe(tmp_path, min_legs=4, max_legs=2)
    with pytest.raises(ValueError):
        _run_with_probe(tmp_path, ranking_metric="made_up")


def test_pre_cutoff_scan_never_freezes(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T10:00:00Z",
            probe_report=_probe_report(),
        )
    assert run.status == "pre_cutoff_scan"
    assert run.cutoff_utc == CUTOFF_SAST
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").exists()
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json").exists()


def test_cutoff_scan_with_probe_freezes_a_receipt_or_no_bet_lock(tmp_path):
    client = FakeEspn()
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=client),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        finals = store.get_game("final1")
    assert run.status in {"frozen_ticket", "frozen_no_bet"}
    assert finals is not None and finals.status is Status.FINAL
    assert finals.actual.home_score == 4.0
    lane_dir = tmp_path / "nhl"
    receipt_path = lane_dir / f"auto_tickets_{DAY}_decision.json"
    if run.status == "frozen_ticket":
        receipt = json.loads(receipt_path.read_text())
        assert all(3.30 <= acca["combined_decimal_odds"] <= 5.00 for acca in receipt["accas"])
        assert all(2 <= acca["leg_count"] <= 3 for acca in receipt["accas"])
        assert receipt["selection_policy"]["ranking_metric"] == "kelly_log_growth"
        assert receipt["schema_version"] == "magolide.paper_ticket_receipt"
        assert receipt["candidate_pool"], "a frozen receipt must carry its pool"
        assert receipt["selection_policy"]["probe_report_used"] is True
        assert (lane_dir / f"auto_tickets_{DAY}.txt").exists()
        assert (lane_dir / "auto_tickets_performance.txt").exists()
        assert (lane_dir / "auto_tickets_performance.json").exists()
        from bullion.replay import check_parity, load_evidence

        parity = check_parity(load_evidence(tmp_path))
        assert parity["parity"] is True, parity["mismatches"]
    else:
        assert (lane_dir / f"auto_tickets_{DAY}_no_bet.json").exists()


def test_frozen_receipt_is_not_rotated_by_a_later_scan(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        first = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        locks = sorted(
            p for p in (tmp_path / "nhl").glob(f"auto_tickets_{DAY}_*.json")
            if p.name.endswith("_decision.json") or p.name.endswith("_no_bet.json")
        )
        assert len(locks) == 1, "the first scan froze exactly one lock"
        assert (tmp_path / "nhl" / f"auto_tickets_{DAY}_calibration.json").exists(), (
            "the freeze also wrote the round-3 calibration sidecar"
        )
        before = locks[0].read_bytes()
        expected = (
            "already_frozen_no_bet"
            if locks[0].name.endswith("_no_bet.json")
            else "already_frozen"
        )
        second = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:30:00Z",
            probe_report=_probe_report(),
        )
    assert first.status in {"frozen_ticket", "frozen_no_bet"}
    assert second.status == expected, "a later tick reads the lock, it never re-derives"
    assert locks[0].read_bytes() == before, "a frozen receipt must be write-once"


def test_summary_pickcenter_prices_a_game_when_scoreboard_odds_are_empty(tmp_path):
    client = PickcenterOnlyEspn()
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=client),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        quotes = store.quotes_for_game("e0")
    assert run.status in {"frozen_ticket", "frozen_no_bet"}
    assert any("/summary?event=e0" in url for url in client.calls)
    assert quotes, "summary pickcenter quotes must be stored for pricing"
    assert {quote.book for quote in quotes} == {"DraftKings"}
    assert all(quote.provenance == "named_book" for quote in quotes)
    coverage = json.loads((tmp_path / "_coverage" / f"nhl_{DAY}.json").read_text())
    gaps_for_e0 = [
        gap for gap in coverage["run"]["gaps"] if gap["game_id"] == "e0"
    ]
    # Discovery still records that the *scoreboard* array was empty; what must
    # not appear is the "unpriceable" gap, because the summary priced the game.
    assert all(gap["reason"] != "no pre-tip quote for forecast" for gap in gaps_for_e0)


class BareOddsEspn(FakeEspn):
    """The live 2026-11-26 shape: a scoreboard with an empty odds array."""

    def __call__(self, url: str):
        self.calls.append(url)
        if "/summary?event=" in url:
            return summary(event_id="final1", home="h1", away="a1", home_score="4", away_score="1")
        return _bare_scoreboard()


def _thin_probe() -> dict:
    """The 2026-12-14 probe shape: real prices, a sample too small to measure."""
    report = _probe_report()
    for entry in report["leagues"]["nhl"]["coverage"]["named_book_pre_tip"].values():
        entry["status"] = "insufficient_sample"
        entry["sample_size"] = 1
        entry["event_coverage"] = 1.0
    return report


def test_a_probe_that_cannot_measure_cannot_unlock_an_unpriced_slate(tmp_path):
    """The probe number alone is never a measurement — rewritten 2026-12-14.

    The earlier version of this test removed ``sample_size``/``status`` from the
    probe and required ``frozen_no_bet`` while the fixture slate was fully
    priced. That assertion merged two different facts: "the probe measured
    nothing" and "this lane has nothing priced today". The live failure of
    2026-12-14 was the first without the second — eng.1 and esp.1 held six and
    five priced fixtures and still priced nothing for a whole day — so a lane
    now asks its own slate. What must not change is the sense in which a probe
    with no measurement is still not evidence: with no priced slate, nothing
    unlocks.
    """
    legacy = _probe_report()
    for entry in legacy["leagues"]["nhl"]["coverage"]["named_book_pre_tip"].values():
        entry.pop("sample_size")
        entry.pop("status")
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=BareOddsEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=legacy,
        )
    assert run.status == "frozen_no_bet"
    assert run.ticket_markets == []
    assert "espn_probe_coverage_insufficient_sample" in run.reason
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").exists()
    # The refusal says what it looked at, so "the probe was thin" can never
    # again be mistaken for "the slate was unpriced".
    assert "probe.slate_census_refused" in [gap.field for gap in run.gaps]


def test_one_priced_fixture_is_not_a_measurement_until_three_markets_agree(tmp_path):
    """The floor counts observations, not fixtures — and still bites.

    A census has no sampling error, so a one-fixture slate is a complete
    measurement of that fixture. But a single parsed row is also what a feed
    glitch looks like, so three priced (fixture, market) observations are
    required — the probe's own floor of three, applied to what a census can
    actually count.
    """
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_thin_probe(),
        )
    # Four fixtures priced in three markets each is twelve observations.
    assert sum(m["priced"] for m in run.slate_coverage.values()) == 12


def test_a_pass_is_superseded_by_a_placement_once_the_prices_arrive(tmp_path):
    """The 2026-12-14 shape: pass early on bad evidence, price later on good.

    eng.1 and esp.1 were passed at 19:15Z under a probe sample taken the
    previous evening. A fresh probe at 19:43Z showed six and five pre-match
    events at 100% coverage — and every later tick was still refused by the
    no-bet file. A pass is not a placement: while fixtures remain to tip, the
    day may still be priced, and the old verdict is kept beside the new one.
    """
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        # 17:15Z: past the cutoff, with no prices on the board at all.
        first = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=BareOddsEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_thin_probe(),
        )
        assert first.status == "frozen_no_bet"
        passed = tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json"
        assert passed.exists()
        passed_bytes = passed.read_bytes()

        # 17:30Z: still before the 18:00Z first tip, and the prices are there.
        second = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:30:00Z",
            probe_report=_thin_probe(),
        )

    assert second.status == "frozen_ticket", "a pass must not outlive its evidence"
    decision = tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json"
    assert decision.exists()
    assert json.loads(decision.read_text())["ticket_decision"]["supersedes_no_bet"] is True
    assert "slate.pass_superseded" in [gap.field for gap in second.gaps]

    # The pass is not deleted and not rewritten: it is kept, dated, beside it.
    superseded = sorted((tmp_path / "nhl").glob(f"auto_tickets_{DAY}_no_bet.superseded-*.json"))
    assert len(superseded) == 1
    assert superseded[0].read_bytes() == passed_bytes
    assert not passed.exists(), "one active receipt per day"

    # And a third tick cannot touch the placement.
    with Store(tmp_path / "db.sqlite") as store:
        third = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:45:00Z",
            probe_report=_thin_probe(),
        )
    assert third.status == "already_frozen"


def test_a_thin_probe_sample_does_not_dark_a_priced_slate(tmp_path):
    """A sample of one cannot speak for a slate that is fully priced.

    Reproduces 2026-12-14: the committed probe sampled 1 Premier League and 2
    LaLiga fixtures, both under the floor of 3, and both lanes went
    ``research_only`` for the day carrying 6 and 5 priced fixtures. The census
    admits them on the same 50% bar over the fixtures actually in hand.
    """
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_thin_probe(),
        )
    assert run.status == "frozen_ticket"
    assert run.ticket_markets, "a priced slate must be able to price a ticket"
    assert run.slate_coverage["moneyline"]["coverage"] == 1.0
    # Four priceable fixtures; the settled one is not offered back to the book.
    assert run.slate_coverage["moneyline"]["offered"] == 4
    assert "probe.slate_census_admitted" in [gap.field for gap in run.gaps]
    admitted = next(g for g in run.gaps if g.field == "probe.slate_census_admitted")
    assert "100%" in admitted.reason and "4/4" in admitted.reason


# ---------------------------------------------------------------------------
# Silent-stall regressions (found in the 2026-11-26 read-only audit, fixed
# before the first live slate on 2026-11-27)
# ---------------------------------------------------------------------------


class StaleFinalEspn:
    """Scoreboard for ``day`` only; a stale event's summary reports ``post``."""

    def __init__(self, board: dict | None = None) -> None:
        self.calls: list[str] = []
        self.board = board or {"events": []}

    def __call__(self, url: str):
        self.calls.append(url)
        if "/summary?event=" in url:
            event_id = url.split("event=")[1].split("&")[0]
            return summary(event_id=event_id, home="h1", away="a1", home_score="4", away_score="1")
        return self.board


STALE_ID = "y1"
STALE_DAY = "2026-11-27"


def _stale_game(store: Store, *, status: Status = Status.SCHEDULED) -> None:
    store.upsert_game(
        Game(
            game_id=STALE_ID,
            league="nhl",
            season="2026",
            home_team_id="h1",
            away_team_id="a1",
            home_name="Home Club",
            away_name="Away Club",
            scheduled_utc=f"{STALE_DAY}T23:00:00Z",
            status=status,
        )
    )


def _pending_receipt(tmp_path) -> None:
    """A yesterday receipt whose only leg is not yet graded."""
    leg = {
        "forecast_id": "fid-y1",
        "pick_id": "fid-y1",
        "game_id": STALE_ID,
        "market": "moneyline",
        "period": "full_game",
        "selection": "home",
        "line": None,
        "book": {
            "book": "DraftKings",
            "provider": "espn",
            "selected_decimal_price": 1.95,
            "side_prices": {"home": 1.95, "away": 1.90},
            "pre_match": True,
        },
        "price_evidence": {"book": "DraftKings", "selected_decimal_price": 1.95},
        "calibrated_probability": 0.55,
        "raw_probability": 0.55,
        "push_probability": 0.0,
        "eligibility": {"acca_eligible": True, "reasons": []},
    }
    receipt = {
        "schema_version": "magolide.paper_ticket_receipt",
        "date": STALE_DAY,
        "league": "NHL",
        "decision_id": "d-y1",
        "status": "frozen",
        "paper_only": True,
        "captured_at": f"{STALE_DAY}T15:00:00Z",
        "frozen_at": f"{STALE_DAY}T15:00:00Z",
        "accas": [
            {
                "ticket_id": "t-y1",
                "ticket_type": "acca",
                "leg_count": 1,
                "combined_decimal_odds": 1.95,
                "stake_units": 1.0,
                "estimated_joint_win_probability": 0.55,
                "legs": [dict(leg)],
            }
        ],
        "singles": [],
        "candidate_pool": [dict(leg)],
        "selection_policy": {"min_leg_odds": 1.20, "max_leg_odds": 3.00},
    }
    lane_dir = tmp_path / "nhl"
    lane_dir.mkdir(parents=True, exist_ok=True)
    (lane_dir / f"auto_tickets_{STALE_DAY}_decision.json").write_text(
        json.dumps(receipt), encoding="utf-8"
    )


def _pool_rows(tmp_path) -> list:
    """The frozen pool of a finished run, whatever the freeze decided."""
    lane_dir = tmp_path / "nhl"
    for name in (f"auto_tickets_{DAY}_decision.json", f"auto_tickets_{DAY}_no_bet.json"):
        path = lane_dir / name
        if path.exists():
            return json.loads(path.read_text()).get("candidate_pool") or []
    return []


def test_pickcenter_only_quotes_reach_scoring_and_price_the_pool(tmp_path):
    """Bug 1: ``score_forecasts`` was fed the scoreboard array only."""
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=PickcenterOnlyEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
    pool = _pool_rows(tmp_path)
    assert pool, "a pickcenter-only slate must still score"
    priced = [row for row in pool if row["game_id"] == "e0"]
    assert priced, "e0 is priced only by its summary pickcenter"
    assert all(row["book"]["selected_decimal_price"] > 1.0 for row in priced)
    assert run.candidate_pool == len(pool)


def test_no_slate_run_refreshes_yesterdays_final_and_settles_its_receipt(tmp_path):
    """Bug 2: the 06:15Z grade cron returned early before settling.

    The stale fixture tips 23:00Z on 2026-11-27, i.e. 01:00 SAST on the 28th but
    18:00 EST on the 27th. Under ET slate bucketing it is *yesterday's* US card,
    so the 28th is genuinely a no-slate day for this lane — and settlement of the
    27th's pending receipt must still run, which is the bug this pins.
    """
    _pending_receipt(tmp_path)
    with Store(tmp_path / "db.sqlite") as store:
        _stale_game(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=StaleFinalEspn()),
            as_of_utc="2026-11-28T06:15:00Z",
            probe_report=_probe_report(),
        )
        refreshed = store.get_game(STALE_ID)
    assert run.status == "no_slate"
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json").exists(), (
        "an ET day with no fixtures is empty, not a missed window"
    )
    assert run.refreshed_finals == 1
    assert refreshed is not None and refreshed.status is Status.FINAL
    assert refreshed.actual is not None and refreshed.actual.home_score == 4.0
    performance = json.loads((tmp_path / "nhl" / "auto_tickets_performance.json").read_text())
    assert performance["settled_positions"] == 1
    assert performance["wins"] == 1
    assert performance["profit_units"] == pytest.approx(0.95)


def test_pre_cutoff_scan_also_refreshes_and_settles(tmp_path):
    """The same stall applied to every lane run before its cutoff."""
    _pending_receipt(tmp_path)
    board = {"events": [event(event_id="e0", date="2026-11-28T18:00:00Z", offers=_offers())]}
    with Store(tmp_path / "db.sqlite") as store:
        _stale_game(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=StaleFinalEspn(board)),
            as_of_utc="2026-11-28T10:00:00Z",
            probe_report=_probe_report(),
        )
        refreshed = store.get_game(STALE_ID)
    assert run.status == "pre_cutoff_scan"
    assert refreshed is not None and refreshed.status is Status.FINAL
    performance = json.loads((tmp_path / "nhl" / "auto_tickets_performance.json").read_text())
    assert performance["settled_positions"] == 1


def test_in_progress_game_is_not_forced_to_a_final(tmp_path):
    """A still-``in`` summary is skipped quietly: no gap, no invented score."""
    class InProgressEspn(StaleFinalEspn):
        def __call__(self, url: str):
            if "/summary?event=" in url:
                self.calls.append(url)
                return summary(state="in", home="h1", away="a1", home_score="2", away_score="1")
            return super().__call__(url)

    with Store(tmp_path / "db.sqlite") as store:
        _stale_game(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=InProgressEspn()),
            as_of_utc="2026-11-28T06:15:00Z",
        )
        game = store.get_game(STALE_ID)
    assert game is not None and game.status is Status.SCHEDULED
    assert run.refreshed_finals == 0
    gaps = [gap for gap in run.gaps if gap.field == "summary.refresh"]
    assert gaps == []


# ---------------------------------------------------------------------------
# Multi-tick quote hygiene: an earlier tick may not price the live board
# ---------------------------------------------------------------------------


def test_second_tick_prices_off_the_live_board_not_the_best_stale_price(tmp_path):
    """The 08:15Z price is dead once the same book quotes 15:00Z."""
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        store.record_quotes(
            [
                BookQuote(
                    game_id="e0",
                    book="DraftKings",
                    market="moneyline",
                    observed_utc="2026-11-28T08:15:00Z",
                    side_prices={"home": 2.60, "away": 1.50},
                    pre_match=True,
                )
            ],
            "nhl",
        )
        run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc=CUTOFF_SAST,
            probe_report=_probe_report(),
        )
    rows = [row for row in _pool_rows(tmp_path) if row["game_id"] == "e0"]
    assert rows, "e0 is on the live board and must still be priced"
    assert {row["book"]["observed_utc"] for row in rows} == {CUTOFF_SAST}
    assert all(row["book"]["selected_decimal_price"] < 2.60 for row in rows)


# ---------------------------------------------------------------------------
# Refresh queue: terminal-but-unplayed fixtures and a bounded, newest-first drain
# ---------------------------------------------------------------------------


class SummaryClient:
    """Minimal ``EspnClient`` stand-in: one canned summary per event id."""

    def __init__(self, payloads: dict | None = None) -> None:
        self.payloads = payloads or {}
        self.calls: list[str] = []

    def summary(self, league, game_id):  # duck-typed stand-in for EspnClient
        self.calls.append(game_id)
        payload = self.payloads.get(game_id)
        if isinstance(payload, Exception):
            raise payload
        if payload is None:
            # Unscripted id: report an in-progress game so the queue moves on.
            return {"header": {"competitions": [{"status": {"type": {"state": "in"}}}]}}
        return payload


def _past_game(store: Store, game_id: str, scheduled_utc: str) -> None:
    store.upsert_game(
        Game(
            game_id=game_id,
            league="nhl",
            season="2026",
            home_team_id="h1",
            away_team_id="a1",
            home_name="Home Club",
            away_name="Away Club",
            scheduled_utc=scheduled_utc,
            status=Status.SCHEDULED,
        )
    )


CANCELED_SUMMARY = {
    "header": {
        "competitions": [
            {
                "date": "2026-11-27T23:00:00Z",
                "status": {"type": {"state": "post", "name": "STATUS_CANCELED", "completed": False}},
                "competitors": [
                    {
                        "homeAway": "home",
                        "team": {"id": "h1", "displayName": "Home Club"},
                        "score": "0",
                    },
                    {
                        "homeAway": "away",
                        "team": {"id": "a1", "displayName": "Away Club"},
                        "score": "0",
                    },
                ],
            }
        ]
    }
}

POSTPONED_SUMMARY = {
    "header": {
        "competitions": [
            {
                "date": "2026-11-27T23:00:00Z",
                "status": {
                    "type": {"state": "post", "name": "STATUS_POSTPONED", "completed": False}
                },
                "competitors": [
                    {"homeAway": "home", "team": {"id": "h1", "displayName": "Home Club"}},
                    {"homeAway": "away", "team": {"id": "a1", "displayName": "Away Club"}},
                ],
            }
        ]
    }
}


def test_refresh_persists_canceled_and_postponed_and_stops_re_fetching_them(tmp_path):
    """A 0-0 ``post`` canceled event is terminal, not a final."""
    with Store(tmp_path / "db.sqlite") as store:
        _past_game(store, "cancel1", "2026-11-27T23:00:00Z")
        _past_game(store, "post1", "2026-11-27T22:00:00Z")
        client = SummaryClient({"cancel1": CANCELED_SUMMARY, "post1": POSTPONED_SUMMARY})
        gaps: list = []
        refreshed = _refresh_recent_finals(
            store, client, LEAGUES["nhl"], "2026-11-28T06:15:00Z", gaps
        )
        assert refreshed == 0
        assert gaps == [], "an off fixture is a fact, not a parser failure"
        canceled = store.get_game("cancel1")
        postponed = store.get_game("post1")
        assert canceled is not None and canceled.status is Status.CANCELLED
        assert canceled.actual is None, "no invented 0-0 final"
        assert postponed is not None and postponed.status is Status.POSTPONED

        # Next tick: terminal fixtures are out of the queue, so zero HTTP calls.
        second = SummaryClient({})
        assert _refresh_recent_finals(
            store, second, LEAGUES["nhl"], "2026-11-28T08:15:00Z", []
        ) == 0
        assert second.calls == []


def test_refresh_adopts_a_rescheduled_fixture(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        _past_game(store, "moved1", "2026-11-27T23:00:00Z")
        rescheduled = {
            "header": {
                "competitions": [
                    {
                        "date": "2026-12-05T02:00:00Z",
                        "status": {"type": {"state": "pre", "name": "STATUS_SCHEDULED"}},
                        "competitors": [
                            {"homeAway": "home", "team": {"id": "h1", "displayName": "Home Club"}},
                            {"homeAway": "away", "team": {"id": "a1", "displayName": "Away Club"}},
                        ],
                    }
                ]
            }
        }
        gaps: list = []
        assert _refresh_recent_finals(
            store, SummaryClient({"moved1": rescheduled}), LEAGUES["nhl"],
            "2026-11-28T06:15:00Z", gaps,
        ) == 0
        game = store.get_game("moved1")
        assert game is not None
        assert game.scheduled_utc == "2026-12-05T02:00:00Z"
        assert game.status is Status.SCHEDULED
        assert gaps == []


def test_refresh_ignores_fixtures_older_than_the_lookback(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        _past_game(store, "ancient", "2026-11-01T23:00:00Z")   # 26 days back
        _past_game(store, "recent", "2026-11-27T23:00:00Z")
        client = SummaryClient({"recent": POSTPONED_SUMMARY})
        _refresh_recent_finals(store, client, LEAGUES["nhl"], "2026-11-28T06:15:00Z", [])
        assert client.calls == ["recent"]
        ancient = store.get_game("ancient")
        assert ancient is not None and ancient.status is Status.SCHEDULED


def test_refresh_drains_the_newest_backlog_first(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_module, "REFRESH_MAX_GAMES", 2)
    with Store(tmp_path / "db.sqlite") as store:
        for index, day in enumerate(["2026-11-20", "2026-11-22", "2026-11-25", "2026-11-27"]):
            _past_game(store, f"old{index}", f"{day}T23:00:00Z")
        client = SummaryClient({})
        gaps: list = []
        _refresh_recent_finals(store, client, LEAGUES["nhl"], "2026-11-28T06:15:00Z", gaps)
    assert client.calls == ["old3", "old2"], "yesterday's finals drain before the tail"
    backlog = [gap for gap in gaps if gap.field == "summary.refresh.backlog"]
    assert backlog and "drains the newest 2" in backlog[0].reason


def test_coverage_records_first_blocker_funnel_and_band_floors(tmp_path):
    """A receipt lists every reason a leg carries, so "which gate stopped this
    lane" is unreadable; the first blocker makes the funnel additive, and a band
    is only meaningful next to the floor it is judged against."""
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T10:00:00Z",
            probe_report=_probe_report(),
        )
    coverage = json.loads(
        (tmp_path / "_coverage" / f"nhl_{DAY}.json").read_text(encoding="utf-8")
    )
    diagnostics = coverage["run"]["diagnostics"]
    counts = diagnostics["first_blocker_counts"]
    assert sum(counts.values()) == run.candidate_pool, "counts must partition the pool"
    assert run.candidate_pool > 0, "the synthetic slate is priced, so there is a funnel"
    for band in diagnostics["prior_roi_bands"].values():
        assert band["status"] is not None
        assert "minimum_samples" in band


def test_frozen_rescan_persists_the_pool_it_discarded(tmp_path):
    """Write-once means a later tick's pool is thrown away. Without this sample a
    leg that turns eligible after the lock leaves only a count behind."""
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        frozen = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:30:00Z",
            probe_report=_probe_report(),
        )
    assert frozen.status in {"already_frozen_no_bet", "already_frozen"}
    coverage = json.loads(
        (tmp_path / "_coverage" / f"nhl_{DAY}.json").read_text(encoding="utf-8")
    )
    scan = coverage["run"]["diagnostics"]["frozen_scan_pool"]
    assert scan["legs_total"] == frozen.candidate_pool
    assert scan["sample_size"] == len(scan["sample"]) <= 24
    for leg in scan["sample"]:
        assert set(leg) == {
            "forecast_id",
            "game_id",
            "calibrated_probability",
            "market",
            "selection",
            "line",
            "price",
            "book",
            "observed_utc",
            "reasons",
        }
        # A re-scan price without identity cannot be joined to the leg it
        # belongs to, so the market move can be seen but never tested.
        assert leg["forecast_id"], "every sampled leg must be identifiable"
    blockers = [bool(leg["reasons"]) for leg in scan["sample"]]
    assert blockers == sorted(blockers), "eligible legs lead the sample"
    # The first freeze may be a ticket or a no-bet depending on the gate's
    # provisional window (a cold lane now admits spread legs that were strictly
    # blocked). Check whichever receipt the write-once lock created.
    receipt_path = tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json"
    alt_path = tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json"
    if not receipt_path.exists() and alt_path.exists():
        receipt_path = alt_path
    frozen_ids = {
        row.get("forecast_id")
        for row in json.loads(receipt_path.read_text(encoding="utf-8"))["candidate_pool"]
    }
    joined = [leg for leg in scan["sample"] if leg["forecast_id"] in frozen_ids]
    assert joined, "the sample must be joinable to the receipt it was discarded against"
    for leg in joined:
        assert leg["calibrated_probability"] is not None


def test_malformed_pool_rows_cannot_break_diagnostics():
    """Instrumentation is not allowed to cost the lane that carries it."""
    run = runner_module.LaneRun(lane="nhl", day=DAY, status="pre_cutoff_scan")
    runner_module._record_pool_diagnostics(
        run, [None, 5, {"eligibility": None}], {"moneyline": None}  # type: ignore[list-item]
    )
    runner_module._record_frozen_scan_sample(run, [None, 7, {"market": "moneyline"}])
    assert run.diagnostics["first_blocker_counts"] == {"malformed_row": 2, "eligible": 1}
    assert run.diagnostics["frozen_scan_pool"]["legs_total"] == 3


def test_forecast_arrival_window_is_first_arrival_not_last_run(tmp_path):
    """A forecast had no arrival timestamp; now the store can answer for one.

    ``created_utc`` is stamped once and ``INSERT OR IGNORE`` never moves it, so
    a lane re-scanned hourly cannot look like it forecast at 14:00Z when the
    snapshot actually landed at 09:00Z — which is the difference between "the
    forecast was late" and "the lane ran again".
    """
    with Store(tmp_path / "db.sqlite") as store:
        forecasts = [
            Forecast(
                game_id="g1",
                league="eng.1",
                scheduled_utc="2026-12-01T20:00:00Z",
                home_name="Home",
                away_name="Away",
                market="moneyline",
                selection="home",
                raw_probability=0.41,
                source="soccer_elo",
            ),
            Forecast(
                game_id="g2",
                league="eng.1",
                scheduled_utc="2026-12-01T20:00:00Z",
                home_name="Home Two",
                away_name="Away Two",
                market="moneyline",
                selection="away",
                raw_probability=0.33,
                source="soccer_elo",
            ),
        ]
        store.record_forecasts(forecasts[:1], DAY)
        store.record_forecasts(forecasts, DAY)  # re-scan: ignored, not re-stamped
        store.conn.execute(
            "UPDATE forecast_snapshots SET created_utc = '2026-12-01T06:16:03Z'"
        )
        store.conn.commit()
        arrival = store.forecast_arrival("eng.1", DAY)
        assert arrival["n"] == 2
        assert arrival["earliest_created_utc"] == "2026-12-01T06:16:03Z"
        assert arrival["latest_created_utc"] == "2026-12-01T06:16:03Z"
        # Another day, another lane: never borrowed from a neighbour.
        assert store.forecast_arrival("eng.1", "2026-11-30") is None
        assert store.forecast_arrival("nhl", DAY) is None


def test_forecast_arrival_lands_in_coverage_and_never_breaks_the_lane():
    run = runner_module.LaneRun(lane="eng.1", day=DAY, status="pre_cutoff_scan")

    class _Store:
        def forecast_arrival(self, league, day):
            return {
                "n": 7,
                "observed_day": day,
                "earliest_created_utc": "2026-12-01T06:16:03Z",
                "latest_created_utc": "2026-12-01T09:58:41Z",
            }

    runner_module._record_forecast_arrival(run, _Store(), "eng.1", DAY)
    assert run.diagnostics["forecast_arrival"]["n"] == 7
    assert run.diagnostics["forecast_arrival"]["latest_created_utc"] < "2026-12-01T10:00:00Z"

    class _Broken:
        def forecast_arrival(self, league, day):
            raise RuntimeError("cache evicted mid-run")

    broken = runner_module.LaneRun(lane="eng.1", day=DAY, status="pre_cutoff_scan")
    runner_module._record_forecast_arrival(broken, _Broken(), "eng.1", DAY)
    assert broken.diagnostics["forecast_arrival_error"] is True
    assert "forecast_arrival" not in broken.diagnostics


def test_any_blocker_counts_measures_reach_first_blocker_measures_the_partition():
    """nba 2026-12-01: 48/48 legs ROI-tagged, 2 first-blocked by it.

    ROI tags are appended last, so a lane blocked on ROI in every market can
    look ROI-free in ``first_blocker_counts``. Both counts are recorded: one
    partitions the pool, the other measures how many legs a gate touches.
    """
    run = runner_module.LaneRun(lane="nba", day=DAY, status="pre_cutoff_scan")
    rows = [
        {"eligibility": {"reasons": ["non_positive_expected_value", "prior_roi_insufficient_sample"]}},
        {"eligibility": {"reasons": ["calibration_not_sufficient_for_accas", "prior_roi_insufficient_sample"]}},
        {"eligibility": {"reasons": ["prior_roi_insufficient_sample"]}},
        {"eligibility": {"reasons": []}},
    ]
    runner_module._record_pool_diagnostics(run, rows, {})
    assert run.diagnostics["first_blocker_counts"] == {
        "non_positive_expected_value": 1,
        "calibration_not_sufficient_for_accas": 1,
        "prior_roi_insufficient_sample": 1,
        "eligible": 1,
    }
    assert sum(run.diagnostics["first_blocker_counts"].values()) == len(rows)
    assert run.diagnostics["any_blocker_counts"] == {
        "prior_roi_insufficient_sample": 3,
        "non_positive_expected_value": 1,
        "calibration_not_sufficient_for_accas": 1,
    }
    # The two measures answer different questions and are allowed to disagree.
    assert run.diagnostics["any_blocker_counts"]["prior_roi_insufficient_sample"] > (
        run.diagnostics["first_blocker_counts"]["prior_roi_insufficient_sample"]
    )


def test_policy_carries_the_model_constants_and_election_visibility(tmp_path):
    """P7: the receipt states the constants it froze under, beside the election.

    The spread/total Brier ride along as EVIDENCE (the election still reads the
    ML), and the margin bound / anchor weight are recorded so a later reader
    can tell which model constants priced the card without re-fitting.
    """
    _run_with_probe(tmp_path)
    policy = _frozen_policy(tmp_path)
    # nhl lane: goals-scale bound, no posted-line anchor.
    assert policy["max_home_margin_edge"] == 0.6
    assert policy["ml_anchor_weight"] is None
    # Election evidence: ML remains the input; spread/total are carried beside it.
    assert isinstance(policy["surface_election_brier_by_source"], dict)
    assert isinstance(policy["surface_election_spread_brier_by_source"], dict)
    assert isinstance(policy["surface_election_total_brier_by_source"], dict)


def test_lane_survives_a_failing_scoreboard_quote_write(tmp_path, monkeypatch):
    """A store write error is a CoverageGap, never a dead lane (contract A4).

    The scoreboard quote write is persistence-only: on failure the tick records
    the gap and continues its run (settlement, coverage, card) instead of
    crashing the lane.
    """
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        calls = {"n": 0}

        def boom(quotes, league_key):
            calls["n"] += 1
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(store, "record_quotes", boom)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=FakeEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        assert calls["n"] >= 1, "the scoreboard quote write was attempted"
        assert run.status not in {"lane_error", "ingest_failed"}, (
            f"capture failure killed the lane: {run.status} {run.reason}"
        )
        assert any(gap.field == "book_capture" for gap in run.gaps)
        assert run.games > 0


def test_pickcenter_pricing_survives_a_failing_capture_write(tmp_path, monkeypatch):
    """The pickcenter fallback prices from memory even when persistence fails.

    The quotes are already parsed when the write is attempted, so a failing
    store must cost evidence, not the fixture: a CoverageGap is logged and the
    forecasts are still priced from the in-memory quotes.
    """
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)

        def boom(quotes, league_key):
            if quotes:
                raise sqlite3.OperationalError("disk I/O error")
            return 0

        monkeypatch.setattr(store, "record_quotes", boom)
        run = run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=PickcenterOnlyEspn()),
            as_of_utc="2026-11-28T17:15:00Z",
            probe_report=_probe_report(),
        )
        assert run.status not in {"lane_error", "ingest_failed"}
        assert any(gap.field == "book_capture" for gap in run.gaps)
        assert run.forecasts > 0, "a capture failure must not cost the fixture its forecasts"


# ---------------------------------------------------------------------------
# The market-profit override must not carry one market's record into another
# ---------------------------------------------------------------------------


def _band(status: str, roi: float) -> dict:
    return {"status": status, "n": 20, "roi": roi, "weight": 20.0}


def test_a_green_market_cannot_reopen_its_losing_neighbour():
    """The exact question: totals unlocks, moneyline does not — and stays shut.

    ncaa_m totals starts winning, the lane's settled cards go green, and the old
    rule downgraded EVERY non_positive market in the lane, so moneyline walked
    back in on totals' money. Both halves are required now.
    """
    from bullion.runner import _market_profit_override

    bands = {"total": _band("non_positive", -0.22), "moneyline": _band("non_positive", -0.08)}
    gaps: list = []
    out = _market_profit_override(
        "ncaa_m",
        bands,
        lane_profit=12.0,
        market_profit={"total": 6.5, "moneyline": -4.0},
        gaps=gaps,
    )
    assert out["total"]["status"] == "provisional_lane_profit_override"
    assert out["total"]["market_profit_units"] == 6.5
    assert out["moneyline"]["status"] == "non_positive", "moneyline earned nothing"
    assert len(gaps) == 1
    assert "total" in gaps[0].reason and "moneyline" not in gaps[0].reason


def test_a_green_lane_alone_lifts_nothing():
    """Lane-level money is not an authority over any single market."""
    from bullion.runner import _market_profit_override

    bands = {"total": _band("non_positive", -0.22), "moneyline": _band("non_positive", -0.08)}
    gaps: list = []
    out = _market_profit_override(
        "ncaa_m",
        bands,
        lane_profit=40.0,
        market_profit={"total": -3.0, "moneyline": -9.0},
        gaps=gaps,
    )
    assert all(band["status"] == "non_positive" for band in out.values())
    assert gaps == []


def test_a_green_market_in_a_red_lane_lifts_nothing():
    """A market's own +0.2u inside a lane that is down 26u is not a verdict."""
    from bullion.runner import _market_profit_override

    bands = {"spread": _band("non_positive", -0.12)}
    gaps: list = []
    out = _market_profit_override(
        "nhl",
        bands,
        lane_profit=-26.89,
        market_profit={"spread": 0.19},
        gaps=gaps,
    )
    assert out["spread"]["status"] == "non_positive"
    assert gaps == []


def test_a_mixed_market_ticket_speaks_for_neither_market(tmp_path):
    """A ticket from two markets cannot credit either one with its result.

    It used to split evenly, which reads neutral and is not: on a mixed ticket
    the blocked market collects half of whatever the market that actually earned
    it produced. Most settled tickets here are mixed (nba 58%, ncaa_m 67%), so
    "half of the neighbour's win" was the normal case, not the corner.
    """
    from bullion.tickets import settled_ticket_profit_by_market

    lane_dir = tmp_path / "ncaa_m"
    lane_dir.mkdir()
    report = {
        "history": [
            {
                "date": "2026-12-10",
                "positions": [
                    {
                        "stake_units": 1.0,
                        "effective_decimal_odds": 3.0,
                        "profit_units": 2.0,
                        "leg_outcomes": ["win", "win"],
                        "legs": [{"market": "total"}, {"market": "moneyline"}],
                    },
                    {
                        "stake_units": 1.0,
                        "effective_decimal_odds": 1.9,
                        "profit_units": 0.9,
                        "leg_outcomes": ["win"],
                        "legs": [{"market": "total"}],
                    },
                    {
                        "stake_units": 1.0,
                        "effective_decimal_odds": 2.0,
                        "profit_units": -1.0,
                        "leg_outcomes": ["loss"],
                        "legs": [{"market": "moneyline"}],
                    },
                ],
            }
        ]
    }
    (lane_dir / "auto_tickets_performance.json").write_text(json.dumps(report))
    profit = settled_ticket_profit_by_market(tmp_path, "ncaa_m")
    # The mixed 3.00 winner contributes nothing to either market.
    assert profit["total"] == pytest.approx(0.9)
    assert profit["moneyline"] == pytest.approx(-1.0)


def test_the_override_reads_flat_units_not_the_staked_bank(tmp_path):
    """A market's sign must not be an artefact of the sizing rule.

    Six days of compounding took esp.1 from 100u to 254u staked while its flat
    record was +0.70u. Reading the bank would let stake path decide admission.
    """
    from bullion.runner import _market_profit_override

    bands = {"total": _band("non_positive", -0.05)}
    gaps: list = []
    out = _market_profit_override(
        "esp.1", bands, lane_profit=0.70, market_profit={"total": 0.83}, gaps=gaps
    )
    assert out["total"]["status"] == "provisional_lane_profit_override"
    assert out["total"]["market_profit_units"] == 0.83
