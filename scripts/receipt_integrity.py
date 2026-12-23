#!/usr/bin/env python3
"""Deleting or rewriting a receipt must be an explicit, visible act.

On 2026-11-29 commit ``7006d8d`` ("baseline reset…") deleted 27 receipts
spanning 2026-11-26..11-29. ``eng.1``'s 2026-11-29 receipt — captured
10:15:27Z, ``no_qualifying_pre_tip_ticket_at_decision_cutoff``, 42 priced
rows — was destroyed, and the 21:16Z tick then wrote a NEW receipt at the
same path: ``captured_at 2026-11-29T21:15:26Z``, ``missed_freeze_window``,
0 rows. The tree went to bed recording a delivery failure that never
happened. This script makes that sequence impossible to commit silently.

Violations (each excused ONLY by a ``[receipt-purge: <reason>]`` marker in
the commit message, with a non-empty reason from the allow-list, AND only
on a pull_request — a direct push to main with a marker is still a
violation):

1. DELETION of any ``localdata/<lane>/auto_tickets_<date>_*.json`` receipt.
2. REWRITE of such a receipt whose ``captured_at`` moves later for the same
   (lane, date) — the fabrication path: a later run replacing an earlier
   freeze with a different verdict. A rewrite whose captured_at is unchanged
   or earlier passes; a receipt that stops parsing counts as destroyed.
3. DELETION of anything under ``localdata/_coverage/`` or
   ``localdata/_runs/``.
4. DELETION of a lane card (``auto_tickets_<date>.txt``) or of
   ``localdata/bullion/auto_ticket_<date>.json`` (receipt
   if present) or ``.txt`` (view) — the cross-league paper ticket. JSON
   uses captured_at monotonicity when present; TXT rewrites are not flagged
   because the view is recomposed per freeze by design.
5. DELETION of ``localdata/bullion/placed.jsonl``, or any change to it other
   than lines added at the end: it is the only copy of what the card bet.

Renames (git R status at 100% similarity) are moves, not deletions, and pass;
a moved-and-changed receipt presents as delete+add and is flagged, because a
receipt whose bytes change in transit is exactly class 2 wearing a different
path. New receipts pass. Ordinary daily/backfill commits touch none of these
and pass without a marker.

Exit codes: 0 clean (or marker accepted); 1 violations present. The marker is
VISIBILITY, not permission: the verdict line names every purged path so a
reviewer sees the deletion even when it is excused.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

DEFAULT_ALLOWED_REASONS = (
    "baseline-reset",
    "archive",
    "lane-root-publish",
    "schema-migration",
)

PLACED_LOG = "localdata/bullion/placed.jsonl"
RECEIPT_RE = re.compile(r"^localdata/[^/]+/auto_tickets_\d{4}-\d{2}-\d{2}_.*\.json$")
AUTOBET_JSON_RE = re.compile(r"^localdata/bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.json$")
AUTOBET_TXT_RE = re.compile(r"^localdata/bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.txt$")
#: Lane cards count too: the final scores are only in their text.
CARD_RE = re.compile(r"^localdata/(bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.(json|txt)|[^/]+/auto_tickets_\d{4}-\d{2}-\d{2}\.txt)$")
PROTECTED_DIR_RE = re.compile(r"^localdata/(_coverage|_runs)/")
MARKER_RE = re.compile(r"\[receipt-purge:\s*([^]]*?)\s*\]")


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    )
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def _changes(repo: Path, base: str, head: str) -> List[Tuple[str, str, Optional[str]]]:
    """(status, path, old_path) with 100%-similarity renames collapsed to R."""
    raw = _git(
        repo, "diff", "--name-status", "-M", "--find-renames=100%", base, head
    )
    rows: List[Tuple[str, str, Optional[str]]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if parts[0].startswith("R"):
            rows.append(("R", parts[2], parts[1]))
        elif parts[0].startswith("C"):
            rows.append(("A", parts[2], None))
        else:
            rows.append((parts[0], parts[1], None))
    return rows


def _captured_at(repo: Path, ref: str, path: str) -> Optional[str]:
    raw = _git(repo, "show", f"{ref}:{path}")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    value = payload.get("captured_at") if isinstance(payload, dict) else None
    return str(value) if value else None


def _content(repo: Path, ref: str, path: str) -> Optional[str]:
    try:
        return _git(repo, "show", f"{ref}:{path}")
    except RuntimeError:
        return None


def purge_marker(repo: Path, head: str, allow_list: Tuple[str, ...]) -> Tuple[bool, str]:
    message = _git(repo, "log", "-1", "--format=%B", head)
    match = MARKER_RE.search(message)
    if not match:
        return (False, "no [receipt-purge: <reason>] marker in the commit message")
    reason = match.group(1).strip()
    if not reason:
        return (False, "receipt-purge marker has an empty reason")
    if reason.lower() not in {item.lower() for item in allow_list}:
        return (
            False,
            f"receipt-purge reason {reason!r} is not in the allow-list "
            f"{sorted(allow_list)}",
        )
    return (True, reason)


def audit(
    repo: Path,
    base: str,
    head: str,
    allow_list: Tuple[str, ...] = DEFAULT_ALLOWED_REASONS,
) -> Tuple[List[str], List[str]]:
    """(violations, excused) — excused lines still name every purged path."""
    violations: List[str] = []
    for status, path, old_path in _changes(repo, base, head):
        if status == "R":
            continue  # a 100% rename is a move, not a destruction
        if status == "D":
            if RECEIPT_RE.match(path):
                violations.append(f"receipt deleted: {path}")
            elif CARD_RE.match(path):
                violations.append(f"ticket card deleted: {path}")
            elif path == PLACED_LOG:
                violations.append(f"placed-ticket log deleted: {path}")
            elif PROTECTED_DIR_RE.match(path):
                violations.append(f"telemetry/history deleted: {path}")
            continue
        if status == "M" and RECEIPT_RE.match(path):
            before = _captured_at(repo, base, path)
            after = _captured_at(repo, head, path)
            if before is None and after is None:
                violations.append(
                    f"receipt rewritten and no longer parses: {path}"
                )
            elif before is not None and after is None:
                violations.append(
                    f"receipt rewritten and no longer parses: {path}"
                )
            elif before is None and after is not None:
                # A previously unparseable file made valid is a repair.
                continue
            elif after > before:
                violations.append(
                    f"receipt captured_at moved later "
                    f"({before} -> {after}): {path}"
                )
        elif status == "M" and AUTOBET_JSON_RE.match(path):
            before = _captured_at(repo, base, path)
            after = _captured_at(repo, head, path)
            if before is None and after is None:
                violations.append(
                    f"autobet receipt rewritten and no longer parses: {path}"
                )
            elif before is not None and after is None:
                violations.append(
                    f"autobet receipt rewritten and no longer parses: {path}"
                )
            elif before is None and after is not None:
                continue
            elif after > before:
                violations.append(
                    f"autobet captured_at moved later "
                    f"({before} -> {after}): {path}"
                )
            else:
                # captured_at same/earlier but content changed — still a rewrite
                before_content = _content(repo, base, path)
                after_content = _content(repo, head, path)
                if before_content != after_content:
                    # Allow monotonic no-change? Any content change without
                    # captured_at bump is still a history rewrite.
                    violations.append(f"autobet receipt content changed: {path}")
        elif status == "M" and path == PLACED_LOG:
            # Append-only: what was placed yesterday must read the same tomorrow.
            before_log, after_log = _content(repo, base, path), _content(repo, head, path)
            if before_log is not None and not (after_log or "").startswith(before_log):
                violations.append(f"placed-ticket log rewritten: {path}")
        elif status == "M" and AUTOBET_TXT_RE.match(path):
            # TXT is a recomposed view (EDGE→MODEL→BANKER per freeze), not a
            # write-once receipt — rewrites are expected as freezes advance.
            # Deletions are still protected above; content changes are not.
            pass
    excused: List[str] = []
    if violations:
        # Purge marker is only honoured on pull_request, never on direct push
        # to main. The daily bot pushes to main, so it must never be able to
        # excuse a deletion with a marker it controls.
        event = os.environ.get("GITHUB_EVENT_NAME", "")
        if event == "push":
            violations.append(
                "not excused: purge marker not accepted on push to main; use pull_request"
            )
        else:
            ok, detail = purge_marker(repo, head, allow_list)
            if ok:
                excused = violations
                excused.append(f"excused by receipt-purge marker: {detail}")
                violations = []
            else:
                violations.append(f"not excused: {detail}")
    return violations, excused


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="base ref (e.g. origin/main)")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repo", default=".")
    parser.add_argument(
        "--allow-reason",
        action="append",
        default=None,
        help="extra receipt-purge reason to accept (repeatable)",
    )
    args = parser.parse_args(argv)
    allow = tuple(DEFAULT_ALLOWED_REASONS) + (
        tuple(args.allow_reason) if args.allow_reason else ()
    )
    try:
        violations, excused = audit(Path(args.repo), args.base, args.head, allow)
    except RuntimeError as exc:
        print(f"AUDIT ERROR: {exc}", file=sys.stderr)
        return 2
    for line in excused:
        print(f"PURGED (marker accepted): {line}")
    for line in violations:
        print(f"VIOLATION: {line}")
    if violations:
        print(
            f"receipt integrity: {len(violations)} violation(s) "
            f"between {args.base} and {args.head}",
            file=sys.stderr,
        )
        return 1
    print(
        f"receipt integrity: clean between {args.base} and {args.head}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
