"""The tick audit's verdicts, over a hermetic repo and over nothing."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.tick_clock import write_heartbeat  # noqa: E402
SCRIPT = ROOT / "scripts" / "tick_audit.py"

SUBJECTS_ALL_LANDED = [
    "2026-12-07T06:16:17Z",
    "2026-12-07T10:16:30Z",
    "2026-12-07T12:16:00Z",
    "2026-12-07T14:16:16Z",
    "2026-12-07T15:16:21Z",
    "2026-12-07T17:16:22Z",
    # 19:16Z deliberately absent: the esp.1 12-07 case.
    "2026-12-07T21:16:16Z",
    "2026-12-07T22:16:00Z",
    "2026-12-07T23:16:00Z",
]


def _repo_with_subjects(tmp_path: Path, subjects) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        "GIT_AUTHOR_NAME": "audit", "GIT_AUTHOR_EMAIL": "audit@example.com",
        "GIT_COMMITTER_NAME": "audit", "GIT_COMMITTER_EMAIL": "audit@example.com",
        "HOME": str(tmp_path),
    }
    def git(*args, **kwargs):
        merged = dict(env, **kwargs.pop("env_extra", {}))
        return subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
            env=merged, **kwargs,
        )
    git("init", "-q")
    git("config", "user.email", "audit@example.com")
    git("config", "user.name", "audit")
    (repo / "localdata").mkdir()
    (repo / "localdata" / "placeholder.txt").write_text("x\n")
    git("add", "-A")
    git("commit", "-qm", "seed")
    for stamp in subjects:
        git("commit", "-qm", f"localdata: daily paper run {stamp}",
            "--allow-empty",
            env_extra={
                "GIT_AUTHOR_DATE": stamp,
                "GIT_COMMITTER_DATE": stamp,
            })
    return repo


def _audit(repo: Path, tmp_path: Path):
    localdata = repo / "localdata"
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--since", "2026-12-07", "--until",
         "2026-12-07", "--repo", str(repo), "--localdata", str(localdata)],
        capture_output=True, text=True,
    )


def test_missing_slot_exits_nonzero_and_names_it(tmp_path):
    repo = _repo_with_subjects(tmp_path, SUBJECTS_ALL_LANDED)
    result = _audit(repo, tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "2026-12-07T19:15:00Z  missing" in result.stdout
    for landed_slot in ("06:15", "10:15", "12:15", "14:15", "15:15",
                        "17:15", "21:15", "22:15", "23:15"):
        assert f"2026-12-07T{landed_slot}:00Z  landed" in result.stdout
    assert "missing slots: 1" in result.stderr


def test_all_slots_landed_exits_zero(tmp_path):
    subjects = [
        s for s in SUBJECTS_ALL_LANDED
    ] + ["2026-12-07T19:16:00Z"]
    repo = _repo_with_subjects(tmp_path, sorted(subjects))
    result = _audit(repo, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("  landed") == 10
    assert "missing" not in result.stdout


def test_corrupt_heartbeat_exits_two(tmp_path):
    repo = _repo_with_subjects(tmp_path, SUBJECTS_ALL_LANDED)
    runs_dir = repo / "localdata" / "_runs"
    runs_dir.mkdir()
    (runs_dir / "heartbeat_1915.json").write_text("{not json")
    result = _audit(repo, tmp_path)
    assert result.returncode == 2, result.stdout + result.stderr
    assert any("unparseable" in line for line in result.stdout.splitlines())


def test_run_file_slot_evidence_is_unioned(tmp_path):
    # A run file carrying tick identity counts even with no git subject.
    repo = _repo_with_subjects(tmp_path, SUBJECTS_ALL_LANDED)
    runs_dir = repo / "localdata" / "_runs"
    runs_dir.mkdir()
    (runs_dir / "daily_2026-12-07.json").write_text(
        '{"schema_version": "bullion.daily_run", "tick_slot_utc": "19:15",'
        ' "dispatched_utc": "2026-12-07T19:15:04Z"}\n'
    )
    result = _audit(repo, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2026-12-07T19:15:00Z  landed" in result.stdout


def test_future_slots_are_not_expected(tmp_path):
    # Auditing a window that reaches today must not fail on slots that have
    # not come due yet.
    repo = _repo_with_subjects(tmp_path, [])
    localdata = repo / "localdata"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--since", "2026-12-07", "--until",
         "2099-12-07", "--repo", str(repo), "--localdata", str(localdata)],
        capture_output=True, text=True,
    )
    # Everything through `now` is missing from an empty history, so this
    # exits 1 — but no 2099 slot may appear as expected.
    assert "2099-12-07" not in result.stdout


def test_capture_twin_cannot_stand_in_for_a_dropped_slot(tmp_path):
    # The 17:46Z capture resolves onto 17:15Z (derive_slot takes the latest tick
    # at-or-before). If the 17:16Z dispatch was dropped, the twin must not make
    # the slot read "landed" — that is the blindness this audit exists to stop.
    subjects = [s for s in SUBJECTS_ALL_LANDED if not s.startswith("2026-12-07T17:")]
    subjects.append("2026-12-07T17:46:00Z")
    repo = _repo_with_subjects(tmp_path, subjects)
    result = _audit(repo, tmp_path)
    lines = result.stdout.splitlines()
    assert result.returncode == 1, result.stdout + result.stderr
    assert "2026-12-07T17:15:00Z  missing" in result.stdout
    assert not any("17:15:00Z  landed" in line for line in lines)
    assert any("off-grid" in line for line in lines), result.stdout


def test_offgrid_heartbeat_does_not_overwrite_the_slot_heartbeat(tmp_path):
    repo = _repo_with_subjects(tmp_path, SUBJECTS_ALL_LANDED)
    runs_dir = repo / "localdata" / "_runs"
    runs_dir.mkdir()
    # On-time landing writes heartbeat_1715.json; the twin must land elsewhere.
    on_time = write_heartbeat(
        repo / "localdata", "17:15", "2026-12-07T17:16:03Z", "2026-12-07T17:16:31Z"
    )
    twin = write_heartbeat(
        repo / "localdata", "17:15", "2026-12-07T17:46:02Z", "2026-12-07T17:46:30Z"
    )
    assert on_time.name == "heartbeat_1715.json"
    assert twin.name == "heartbeat_1715_offgrid_1746.json"
    assert json.loads(on_time.read_text())["dispatched_utc"] == "2026-12-07T17:16:03Z"


def test_a_slot_held_only_by_a_twin_heartbeat_is_missing(tmp_path):
    subjects = [s for s in SUBJECTS_ALL_LANDED if not s.startswith("2026-12-07T17:")]
    repo = _repo_with_subjects(tmp_path, subjects)
    runs_dir = repo / "localdata" / "_runs"
    runs_dir.mkdir()
    write_heartbeat(
        repo / "localdata", "17:15", "2026-12-07T17:46:02Z", "2026-12-07T17:46:30Z"
    )
    result = _audit(repo, tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "2026-12-07T17:15:00Z  missing" in result.stdout


def test_slotless_heartbeat_is_unscheduled_not_unparseable(tmp_path):
    # The capture ticks before the day's first slot carry no slot. They are
    # expected: reported, and never mistaken for corrupt input (exit 2).
    repo = _repo_with_subjects(tmp_path, SUBJECTS_ALL_LANDED)
    write_heartbeat(repo / "localdata", None, "2026-12-07T05:16:02Z", "2026-12-07T05:16:30Z")
    result = _audit(repo, tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr  # 19:15 still missing
    assert "unscheduled" in result.stdout
    assert "unparseable" not in result.stdout
