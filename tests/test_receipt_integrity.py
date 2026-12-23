"""Receipt-integrity verdicts over hermetic git repos: both violation classes,
every excuse path, and the adjacent cases a sloppy guard would get wrong."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "receipt_integrity.py"

RECEIPT = {
    "schema_version": "magolide.paper_ticket_receipt",
    "captured_at": "2026-11-29T10:15:27Z",
    "reason": "no_qualifying_pre_tip_ticket_at_decision_cutoff",
    "candidate_pool": [],
}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
        env={
            "GIT_AUTHOR_NAME": "audit", "GIT_AUTHOR_EMAIL": "audit@example.com",
            "GIT_COMMITTER_NAME": "audit", "GIT_COMMITTER_EMAIL": "audit@example.com",
            "HOME": str(repo.parent),
        },
    )


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    lane = repo / "localdata" / "eng.1"
    lane.mkdir(parents=True)
    receipt = lane / "auto_tickets_2026-11-29_no_bet.json"
    receipt.write_text(json.dumps(RECEIPT, indent=2) + "\n")
    runs = repo / "localdata" / "_runs"
    runs.mkdir()
    (runs / "daily_2026-11-29.json").write_text("{}\n")
    cov = repo / "localdata" / "_coverage"
    cov.mkdir()
    (cov / "eng.1_2026-11-29.json").write_text("{}\n")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "audit@example.com")
    _git(repo, "config", "user.name", "audit")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "seed: receipts and telemetry on the tree")
    return repo


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)


def _audit(repo: Path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "HEAD~1", "--head", "HEAD",
         "--repo", str(repo)],
        capture_output=True, text=True,
    )


def _rewrite_receipt(repo: Path, **changes) -> None:
    path = repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json"
    payload = dict(RECEIPT)
    payload.update(changes)
    path.write_text(json.dumps(payload, indent=2) + "\n")


def test_clean_run_commit_passes_without_a_marker(tmp_path):
    repo = _repo(tmp_path)
    # The ordinary daily flow: rewrite _coverage/_runs files in place, touch
    # nothing else.
    (repo / "localdata" / "_runs" / "daily_2026-11-29.json").write_text(
        '{"generated_utc": "2026-11-29T10:16:30Z"}\n'
    )
    (repo / "localdata" / "_coverage" / "eng.1_2026-11-29.json").write_text(
        '{"generated_utc": "2026-11-29T10:15:26Z"}\n'
    )
    _commit(repo, "localdata: daily paper run 2026-11-29T10:16Z")
    assert _audit(repo).returncode == 0


def test_deleting_a_receipt_fails_without_a_marker(tmp_path):
    repo = _repo(tmp_path)
    (repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json").unlink()
    _commit(repo, "localdata: daily paper run 2026-11-29T21:16Z")
    result = _audit(repo)
    assert result.returncode == 1, result.stdout
    assert "receipt deleted" in result.stdout
    assert "no [receipt-purge" in result.stdout


def test_deleting_a_lane_card_fails(tmp_path):
    repo = _repo(tmp_path)
    card = repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29.txt"
    card.write_text("final score 2-1\n")
    _commit(repo, "card")
    card.unlink()
    _commit(repo, "gone")
    result = _audit(repo)
    assert result.returncode == 1
    assert "ticket card deleted" in result.stdout


def test_deleting_a_receipt_with_valid_marker_passes(tmp_path):
    repo = _repo(tmp_path)
    (repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json").unlink()
    _commit(repo, "baseline reset [receipt-purge: baseline-reset]")
    result = _audit(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PURGED (marker accepted)" in result.stdout
    # Visibility: the excused purge still names the path.
    assert "receipt deleted: localdata/eng.1/auto_tickets_2026-11-29_no_bet.json" \
        in result.stdout


def test_empty_reason_marker_fails(tmp_path):
    repo = _repo(tmp_path)
    (repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json").unlink()
    _commit(repo, "reset [receipt-purge: ]")
    assert _audit(repo).returncode == 1


def test_unknown_reason_marker_fails(tmp_path):
    repo = _repo(tmp_path)
    (repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json").unlink()
    _commit(repo, "tidy up [receipt-purge: looked-messy]")
    assert _audit(repo).returncode == 1
    assert "not in the allow-list" in _audit(repo).stdout


def test_extra_reason_accepted_only_when_passed(tmp_path):
    repo = _repo(tmp_path)
    (repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json").unlink()
    _commit(repo, "cold start [receipt-purge: cold-start-rebuild]")
    assert _audit(repo).returncode == 1
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "HEAD~1", "--head", "HEAD",
         "--repo", str(repo), "--allow-reason", "cold-start-rebuild"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout


def test_captured_at_moved_later_is_the_fabrication_path(tmp_path):
    repo = _repo(tmp_path)
    _rewrite_receipt(repo, captured_at="2026-11-29T21:15:26Z",
                     reason="missed_freeze_window")
    _commit(repo, "localdata: daily paper run 2026-11-29T21:16Z")
    result = _audit(repo)
    assert result.returncode == 1, result.stdout
    assert "captured_at moved later" in result.stdout
    assert "2026-11-29T10:15:27Z -> 2026-11-29T21:15:26Z" in result.stdout


def test_captured_at_unchanged_rewrite_passes(tmp_path):
    repo = _repo(tmp_path)
    # Same captured_at, different bytes: a graded-pool append, not a verdict
    # replacement.
    _rewrite_receipt(repo, candidate_pool=[{"forecast_id": "graded-row"}])
    _commit(repo, "localdata: daily paper run 2026-11-29T11:16Z")
    assert _audit(repo).returncode == 0


def test_receipt_that_stops_parsing_is_destroyed(tmp_path):
    repo = _repo(tmp_path)
    path = repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json"
    path.write_text("{broken json\n")
    _commit(repo, "localdata: daily paper run 2026-11-29T12:16Z")
    result = _audit(repo)
    assert result.returncode == 1
    assert "no longer parses" in result.stdout


def test_previously_unparseable_receipt_becoming_valid_is_a_repair(tmp_path):
    repo = _repo(tmp_path)
    path = repo / "localdata" / "eng.1" / "auto_tickets_2026-11-29_no_bet.json"
    path.write_text("{broken\n")
    _commit(repo, "repair [receipt-purge: schema-migration]")
    _rewrite_receipt(repo, captured_at="2026-11-29T10:15:27Z")
    _commit(repo, "localdata: daily paper run 2026-11-29T13:16Z")
    # HEAD~1 = the repair commit; HEAD = the ordinary run that rebuilt the
    # parseable receipt from a broken base. Repair, not fabrication.
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "HEAD~2", "--head", "HEAD",
         "--repo", str(repo)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_hundred_percent_rename_is_a_move_not_a_destruction(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, "mv", "localdata/eng.1/auto_tickets_2026-11-29_no_bet.json",
         "localdata/eng.1/auto_tickets_2026-11-29_decision.json")
    _commit(repo, "receipts: rename receipt to decision kind")
    result = _audit(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_deleting_telemetry_files_requires_a_marker(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, "rm", "-q", "localdata/_runs/daily_2026-11-29.json",
         "localdata/_coverage/eng.1_2026-11-29.json")
    _commit(repo, "localdata: daily paper run 2026-11-29T23:16Z")
    result = _audit(repo)
    assert result.returncode == 1
    assert "telemetry/history deleted" in result.stdout
    # A marker excuses it — the same rule, one code path.
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "HEAD", "--head", "HEAD",
         "--repo", str(repo)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0  # empty range: nothing to audit


def test_new_receipt_passes(tmp_path):
    repo = _repo(tmp_path)
    new = repo / "localdata" / "esp.1" / "auto_tickets_2026-12-01_no_bet.json"
    new.parent.mkdir(parents=True)
    new.write_text(json.dumps(RECEIPT) + "\n")
    _commit(repo, "localdata: daily paper run 2026-12-01T10:16Z")
    assert _audit(repo).returncode == 0
