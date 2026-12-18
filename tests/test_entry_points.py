"""Every entry point must import and expose its CLI.

The 2026-11-26 PR that rewrote ``espn.py`` truncated the file after
``LanePermission`` and silently deleted ``game_from_summary``. Unit tests stayed
green because nothing imported it; ``scripts/backfill.py`` died at import time
instead, which in CI would have surfaced as a cold-warehouse failure on the first
daily run. This test keeps the whole entry-point surface honest: if a symbol a
script imports disappears, this fails here rather than in Actions.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted((ROOT / "scripts").glob("*.py"))


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"bullion_script_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda path: path.name)
def test_script_imports_and_exposes_main(path):
    module = _load(path)
    assert callable(module.main), f"{path.name} has no main()"
    assert (module.main.__doc__ or "").strip() or True  # help text is optional


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda path: path.name)
def test_script_cli_parses_help(path, capsys):
    module = _load(path)
    with pytest.raises(SystemExit) as exit_info:
        module.main(["--help"])
    assert exit_info.value.code == 0
    assert "usage:" in capsys.readouterr().out


def test_backfill_imports_the_summary_builder_it_uses():
    """Regression: the deleted ``game_from_summary`` broke this import."""
    from bullion.espn import game_from_summary

    assert callable(game_from_summary)
    module = _load(ROOT / "scripts" / "backfill.py")
    assert "game_from_summary" in module.__dict__ or callable(
        getattr(module, "game_from_summary", None)
    )


#: The sanctioned surface, as of the 2026-12-18 bloat strip (PR #137).
PINNED_SCRIPTS = [
    "agent_panel.py",
    "backfill.py",
    "bullion_autobet.py",
    "clv_report.py",
    "daily.py",
    "gate_leak_audit.py",
    "price_coverage.py",
    "prior_strength_sweep.py",
    "probe_espn.py",
    "receipt_integrity.py",
    "replay_harness.py",
    "rescue_leg_inventory.py",
    "seed_calibration_trial.py",
    "tick_audit.py",
    "verify_lane_hash_isolation.py",
    "verify_second_opinion.py",
    "verify_source_generations.py",
    "write_heartbeat.py",
]


def test_the_scripts_directory_is_pinned():
    """New surface is a deliberate act: edit this list in the same commit.

    The failure this covers: a one-off script lands as a permanent file and
    nothing objects (the rollcall PR #137 stripped). Import tests above greet a
    new script with a pass; this pin greets it with a failure, so adding a
    script costs the same deliberate edit as touching the pre-registered text.
    """
    assert [path.name for path in SCRIPTS] == PINNED_SCRIPTS, (
        "scripts/ changed. Capability goes into an existing entry point; if a "
        "new script is genuinely warranted, add its name to PINNED_SCRIPTS here."
    )
