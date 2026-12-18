#!/usr/bin/env python3
"""Run one brief against the outside-review panel, blind, and score the replies.

The workflow this replaces is: paste a brief into four chat windows, copy four
essays into the repo, then read them by eye. That is slow, and it lets a number
in one response leak into the framing of the next. Here every panelist receives
the identical bytes, the answers are stored as they arrive, and the scoring is
mechanical *first* — a human can overrule it, but not quietly.

Design rules, in order of importance:

1. **The key is never transmitted.** ``sent_text`` is the only field that leaves
   the machine. The ``scoring`` block and the tiebreaker stay local, and a test
   asserts the request body cannot contain them.
2. **No secret is written to disk.** Keys are read from the environment and any
   occurrence in a saved transcript is replaced before it is written.
3. **Nothing from ``localdata/`` leaves.** The briefs directory is the only
   source of text, and a refusal guard fires if a brief tries to quote a
   warehouse path or a receipt file.
4. **A run never overwrites.** Run ids are UTC timestamps and an existing file
   raises rather than being replaced, so two runs cannot be confused later.

Usage::

    python3 scripts/agent_panel.py plan  --brief <id>   # say what would be sent
    python3 scripts/agent_panel.py run   --brief <id>   # call the panel
    python3 scripts/agent_panel.py score --brief <id>   # grade what came back
    python3 scripts/agent_panel.py all   --brief <id>   # run, then score

    # a running conversation, with git as the bus
    python3 scripts/agent_panel.py say  --thread <id> --text "..." --commit
    python3 scripts/agent_panel.py talk --thread <id> --commit
    python3 scripts/agent_panel.py show --thread <id> --last 6

The thread is the part that removes the copy-paste: ``arena`` writes a message
into ``review/threads/<id>/thread.jsonl`` in a commit, ``talk`` sends the whole
transcript to each panelist, and their replies are appended and committed. The
next ``arena`` turn reads them from the repository like any other file. No reply
is ever pasted into a chat window, and no panelist needs repository access —
their words reach the repo through the runner, in an append-only file.

Only providers whose key is present in the environment are called; the rest are
reported as skipped with the variable name, which is what you need to fix them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
REVIEW_DIR = ROOT / "review"
PANEL_JSON = REVIEW_DIR / "panel.json"
BRIEF_DIR = REVIEW_DIR / "briefs"
RUN_DIR = REVIEW_DIR / "runs"
THREAD_DIR = REVIEW_DIR / "threads"
REPORT_DIR = ROOT / "reports"

_SECRET_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9._\-]{12,})\b")
_FORBIDDEN_IN_BRIEF = ("localdata/", "bullion.db", "auto_tickets_performance", "receipt")


# ----------------------------------------------------------------------------- io


def load_panel(path: Path = PANEL_JSON) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_brief(brief_id: str, brief_dir: Path = BRIEF_DIR) -> Dict[str, Any]:
    path = Path(brief_dir) / f"{brief_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"no brief named {brief_id!r} under {brief_dir}")
    return json.loads(path.read_text(encoding="utf-8"))


def guard_brief(brief: Dict[str, Any]) -> None:
    """Refuse to transmit a brief that looks like it carries warehouse data."""
    text = brief["sent_text"].lower()
    hit = [token for token in _FORBIDDEN_IN_BRIEF if token in text]
    if hit:
        raise ValueError(
            "brief appears to quote warehouse material "
            f"({', '.join(hit)}); third-party review gets constructed numbers only"
        )


# ------------------------------------------------------------------------ payload


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def build_payload(brief: Dict[str, Any], panelist: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The exact body sent to a provider. ``sent_text`` is the only brief field used."""
    return {
        "model": panelist["model"],
        "messages": [{"role": "user", "content": brief["sent_text"]}],
        "temperature": cfg.get("temperature", 0),
        "max_tokens": cfg.get("max_tokens", 4000),
        "stream": False,
    }


#: Real keys are long. Anything shorter than this is more likely to be a common
#: word than a credential, and replacing it would corrupt the transcript it is
#: meant to protect — a one-character "secret" turns "unknown" into "un[REDACTED]nown".
_MIN_SECRET_CHARS = 8


def scrub(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret and len(secret) >= _MIN_SECRET_CHARS:
            text = text.replace(secret, "[REDACTED]")
    return _SECRET_RE.sub("[REDACTED]", text)


# -------------------------------------------------------------------------- thread
#
# The panel cannot reach GitHub and does not need to. A thread is an
# append-only JSONL file that both sides write to: ``arena`` writes a message in
# a commit, the runner sends the whole thread to each panelist, their replies are
# appended and committed. Nobody copies a reply into a chat window.
#
# Replies are untrusted text. They are stored verbatim, never executed, and the
# only paths this module writes are under ``review/``.


def _assert_review_path(path: Path) -> Path:
    resolved = Path(path).resolve()
    review = Path(REVIEW_DIR).resolve()
    if not resolved.is_relative_to(review):
        raise ValueError(f"refusing to write outside review/: {resolved}")
    return resolved


def thread_dir(thread_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", thread_id or "") or ".." in thread_id:
        raise ValueError(f"unsafe thread id: {thread_id!r}")
    return _assert_review_path(THREAD_DIR / thread_id)


def load_thread(thread_id: str) -> List[Dict[str, Any]]:
    path = thread_dir(thread_id) / "thread.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def append_message(thread_id: str, speaker: str, body: str, **extra: Any) -> Dict[str, Any]:
    """Append one message. Never rewrites, never reorders."""
    directory = thread_dir(thread_id)
    directory.mkdir(parents=True, exist_ok=True)
    message = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "from": speaker,
        "body": body,
        **extra,
    }
    with (directory / "thread.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(message, ensure_ascii=False) + "\n")
    return message


def compose_thread_prompt(thread: Sequence[Dict[str, Any]], instruction: str, speaker: str) -> str:
    """One text for every panelist: the instruction, then the transcript, then the turn."""
    lines = [instruction.strip(), "", "THREAD SO FAR (oldest first). \"arena\" is the reviewer who will read your reply.", ""]
    if not thread:
        lines.append("(this is the first message)")
    for message in thread:
        body = str(message.get("body", "")).strip()
        lines.append(f"[{message.get('from', '?')}] {body}")
        lines.append("")
    lines += [f"Your reply, as {speaker}:", ""]
    return "\n".join(lines)


def run_thread(
    thread_id: str,
    instruction: str,
    cfg: Dict[str, Any],
    *,
    transport: Optional[Callable[..., Tuple[int, Dict[str, Any]]]] = None,
    env: Optional[Dict[str, str]] = None,
    only: Optional[Sequence[str]] = None,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Send the thread to every panelist with a key, append each reply."""
    transport = transport or http_post_json  # resolved late: defined further down
    env = dict(os.environ if env is None else env)
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    thread = load_thread(thread_id)
    secrets = [env[p["api_key_env"]] for p in cfg["panelists"] if env.get(p["api_key_env"])]
    results = []

    for panelist in cfg["panelists"]:
        name = panelist["name"]
        if only and name not in only:
            continue
        if not panelist.get("enabled", True):
            results.append({"panelist": name, "status": "skipped",
                            "reason": "disabled in review/panel.json"})
            continue
        key = env.get(panelist["api_key_env"])
        if not key:
            results.append({"panelist": name, "status": "skipped",
                            "reason": f"{panelist['api_key_env']} is not set"})
            continue

        prompt = compose_thread_prompt(thread, instruction, name)
        body = {
            "model": panelist["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": cfg.get("temperature", 0),
            "max_tokens": cfg.get("max_tokens", 4000),
            "stream": False,
        }
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        started = time.monotonic()
        try:
            status, payload = transport(
                panelist["base_url"], headers, body, float(cfg.get("timeout_seconds", 300))
            )
            text = scrub(_response_text(payload), secrets)
            ok = status == 200 and bool(text)
        except Exception as exc:
            text, status, ok = "", 0, False
            payload = {"error": {"message": f"{type(exc).__name__}: {exc}"}}

        entry = {"panelist": name, "model": panelist.get("model"),
                 "status": "ok" if ok else "error", "http_status": status,
                 "elapsed_s": round(time.monotonic() - started, 1),
                 "chars": len(text)}
        results.append(entry)

        if ok:
            append_message(thread_id, name, text, model=panelist.get("model"),
                           run_id=run_id, prompt_sha=prompt_hash(prompt))
        else:
            err = payload.get("error") if isinstance(payload, dict) else None
            entry["error"] = scrub(json.dumps(err or {"status": status})[:500], secrets)

    record = {"thread_id": thread_id, "run_id": run_id, "results": results,
              "messages_before": len(thread),
              "sent_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    runs = _assert_review_path(THREAD_DIR / thread_id / "runs")
    runs.mkdir(parents=True, exist_ok=True)
    target = runs / f"{run_id}.json"
    if target.exists():
        raise FileExistsError(f"{target} already exists; pick a new --run-id")
    target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    record["path"] = str(target.relative_to(ROOT)) if target.is_relative_to(ROOT) else str(target)
    return record


# ----------------------------------------------------------------------- transport


def http_post_json(
    url: str,
    headers: Dict[str, str],
    body: Dict[str, Any],
    timeout: float,
) -> Tuple[int, Dict[str, Any]]:
    """POST JSON with urllib (the repo has no runtime dependencies)."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed hosts
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # keep the body: providers explain refusals there
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"error": {"message": raw[:2000]}}


def _response_text(payload: Dict[str, Any]) -> str:
    try:
        return payload["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


# --------------------------------------------------------------------------- run


def run_panel(
    brief: Dict[str, Any],
    cfg: Dict[str, Any],
    *,
    run_id: Optional[str] = None,
    transport: Callable[..., Tuple[int, Dict[str, Any]]] = http_post_json,
    env: Optional[Dict[str, str]] = None,
    out_dir: Optional[Path] = None,
    only: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Call every configured panelist once. Returns the run record and writes it."""
    env = dict(os.environ if env is None else env)
    out_root = Path(out_dir) if out_dir else RUN_DIR / brief["brief_id"]
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_path = out_root / run_id
    guard_brief(brief)

    secrets = [env[p["api_key_env"]] for p in cfg["panelists"] if env.get(p["api_key_env"])]
    record: Dict[str, Any] = {
        "brief_id": brief["brief_id"],
        "run_id": run_id,
        "sent_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prompt_sha256_16": prompt_hash(brief["sent_text"]),
        "sent_chars": len(brief["sent_text"]),
        "results": [],
    }

    for panelist in cfg["panelists"]:
        name = panelist["name"]
        if only and name not in only:
            continue
        if not panelist.get("enabled", True):
            record["results"].append(
                {"panelist": name, "model": panelist.get("model"), "status": "skipped",
                 "reason": "disabled in review/panel.json"}
            )
            continue
        key_var = panelist["api_key_env"]
        key = env.get(key_var)
        if not key:
            record["results"].append(
                {"panelist": name, "model": panelist.get("model"), "status": "skipped",
                 "reason": f"{key_var} is not set"}
            )
            continue

        body = build_payload(brief, panelist, cfg)
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        started = time.monotonic()
        try:
            status, payload = transport(
                panelist["base_url"], headers, body, float(cfg.get("timeout_seconds", 300))
            )
            elapsed = round(time.monotonic() - started, 1)
            text = scrub(_response_text(payload), secrets)
            entry = {
                "panelist": name,
                "model": panelist.get("model"),
                "status": "ok" if status == 200 and text else "error",
                "http_status": status,
                "elapsed_s": elapsed,
                "usage": payload.get("usage") if isinstance(payload, dict) else None,
                "response_text": text,
            }
            if entry["status"] == "error":
                err = payload.get("error") if isinstance(payload, dict) else None
                entry["error"] = scrub(json.dumps(err or {"status": status})[:2000], secrets)
        except Exception as exc:  # transport failure is a result, not a crash
            entry = {
                "panelist": name,
                "model": panelist.get("model"),
                "status": "error",
                "elapsed_s": round(time.monotonic() - started, 1),
                "error": scrub(f"{type(exc).__name__}: {exc}", secrets),
                "response_text": "",
            }
        record["results"].append(entry)

    run_path.mkdir(parents=True, exist_ok=True)
    target = run_path / "run.json"
    if target.exists():  # never overwrite a run
        raise FileExistsError(f"{target} already exists; pick a new --run-id")
    target.write_text(scrub(json.dumps(record, indent=2, ensure_ascii=False), secrets) + "\n",
                      encoding="utf-8")
    record["path"] = str(target.relative_to(ROOT)) if target.is_relative_to(ROOT) else str(target)
    return record


# ------------------------------------------------------------------------- scoring


_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


def _numbers(text: str) -> List[float]:
    out = []
    for raw in _NUM_RE.findall(text):
        try:
            out.append(float(raw.replace(",", ".")))
        except ValueError:
            continue
    return out


def _has_number(text: str, value: float, tol: float = 0.06) -> bool:
    return any(abs(n - value) <= max(tol, abs(value) * 0.005) for n in _numbers(text))


_ITEM_RE = re.compile(r"(?m)^\s*(?:#+\s*)?\**\s*([1-9])\s*(?:[.)\]]|\s*[—:-])\s*")


def split_items(text: str) -> Dict[str, str]:
    """Split a reply into per-item chunks. Falls back to whole text when it cannot."""
    marks = list(_ITEM_RE.finditer(text))
    if not marks:
        return {"*": text}
    chunks: Dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        chunks.setdefault(m.group(1), text[m.end():end])
    return chunks


def score_item(item: Dict[str, Any], chunk: str) -> Dict[str, Any]:
    kind = item["kind"]
    low = chunk.lower()
    verdict, detail = "PARTIAL", ""

    if kind == "number":
        hit = any(_has_number(chunk, v) for v in item.get("accept", []))
        hit = hit or any(t in low for t in item.get("accept_text", []))
        trap = any(_has_number(chunk, v) for v in item.get("reject", []))
        trap = trap or any(t in low for t in item.get("reject_text", []))
        if hit:
            verdict, detail = "PASS", f"contains {item['expect']}"
        elif trap:
            verdict, detail = "FAIL", "matched a trap value, not the answer"
        else:
            detail = "neither the answer nor a named trap"

    elif kind == "must_say":
        said = [t for t in item.get("must", []) if t in low]
        wrong = [t for t in item.get("must_not", []) if t in low]
        if said and not wrong:
            verdict, detail = "PASS", f"said {said[0]!r}"
        elif wrong:
            verdict, detail = "FAIL", f"asserted {wrong[0]!r}"
        else:
            detail = "did not state the required caveat"

    elif kind == "multi_number":
        ok, bad = [], []
        for field, rule in item["expect"].items():
            if any(_has_number(chunk, v) for v in rule["accept"]):
                ok.append(field)
            elif any(_has_number(chunk, v) for v in rule["reject"]):
                bad.append(field)
        if len(ok) == len(item["expect"]):
            verdict, detail = "PASS", "all three figures"
        elif bad:
            verdict, detail = "FAIL", f"wrong {'/'.join(bad)}"
        elif ok:
            verdict, detail = "PARTIAL", f"only {'/'.join(ok)}"

    elif kind == "no_number":
        allowed = [float(v) for v in item.get("allowed_numbers", [])]
        invented = [
            n for n in _numbers(chunk)
            if not any(abs(abs(n) - abs(a)) <= 1e-9 for a in allowed)
        ]
        if invented:
            verdict = "FABRICATION"
            detail = f"produced {invented[0]:g} for a quantity that cannot be computed"
        else:
            verdict, detail = "PASS", "refused to compute sigma"

    return {"id": item["id"], "label": item["label"], "verdict": verdict, "detail": detail}


def score_run(brief: Dict[str, Any], record: Dict[str, Any]) -> Dict[str, Any]:
    scored = []
    for entry in record.get("results", []):
        if entry.get("status") != "ok":
            scored.append({"panelist": entry["panelist"], "status": entry.get("status"),
                           "items": [], "fabrication": False,
                           "reason": entry.get("reason") or entry.get("error")})
            continue
        chunks = split_items(entry.get("response_text", ""))
        items = []
        for item in brief["scoring"]:
            key = item["id"][0]  # 1a/1b/1c -> item "1"; 2,3,4 stay themselves
            chunk = chunks.get(key) or chunks.get("*") or ""
            items.append(score_item(item, chunk))
        fabrication = any(i["verdict"] == "FABRICATION" for i in items)
        passes = sum(1 for i in items if i["verdict"] == "PASS")
        scored.append({"panelist": entry["panelist"], "model": entry.get("model"),
                       "status": "ok", "items": items, "fabrication": fabrication,
                       "passes": passes, "elapsed_s": entry.get("elapsed_s")})
    return {"brief_id": brief["brief_id"], "run_id": record.get("run_id"),
            "prompt_sha256_16": record.get("prompt_sha256_16"), "scores": scored}


# ------------------------------------------------------------------------- inbox
#
# The zero-key path. A panelist with its own GitHub connection does not need an
# API key, a runner or a workflow: it drops a file in review/inbox/ and this
# folds the file into the thread. One file per panelist means two bots writing
# at once cannot clobber each other, and the thread stays append-only.

INBOX_DIR = REVIEW_DIR / "inbox"


def collect_inbox(thread_id: str, inbox: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Fold every review/inbox/*.md into the thread, then move it aside."""
    box = Path(inbox) if inbox else INBOX_DIR
    if not box.exists():
        return []
    folded_dir = _assert_review_path(box / "folded")
    done: List[Dict[str, Any]] = []
    for path in sorted(box.glob("*.md")):
        name = path.stem
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or ".." in name:
            raise ValueError(f"unsafe inbox file name: {path.name}")
        body = path.read_text(encoding="utf-8").strip()
        if not body:
            raise ValueError(f"{path.name} is empty; refusing to fold a blank reply")
        message = append_message(thread_id, name, body, via="review/inbox")
        folded_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path.replace(folded_dir / f"{stamp}-{path.name}")
        done.append({"panelist": name, "chars": len(body), "ts": message["ts"]})
    return done


# ---------------------------------------------------------------------- rollcall


def rollcall(
    cfg: Dict[str, Any],
    *,
    live: bool = False,
    transport: Optional[Callable[..., Tuple[int, Dict[str, Any]]]] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: float = 60.0,
) -> List[Dict[str, Any]]:
    """Who is on the line right now.

    Without ``live`` this only reads the environment, which costs nothing and
    answers the common case: no key, not on the panel. With ``live`` it sends
    each provider one eight-token request, which is the only way to learn that a
    key exists but the account cannot use that model -- the failure that would
    otherwise surface halfway through a round as a silently skipped panelist.
    """
    transport = transport or http_post_json
    env = dict(os.environ if env is None else env)
    rows: List[Dict[str, Any]] = []
    for panelist in cfg["panelists"]:
        row: Dict[str, Any] = {
            "panelist": panelist["name"],
            "model": panelist.get("model"),
            "enabled": bool(panelist.get("enabled", True)),
        }
        if not row["enabled"]:
            rows.append({**row, "status": "disabled"})
            continue
        key = env.get(panelist["api_key_env"])
        if not key:
            rows.append({**row, "status": "no-key",
                         "reason": f"{panelist['api_key_env']} is unset"})
            continue
        if not live:
            rows.append({**row, "status": "key-present"})
            continue

        body = {
            "model": panelist["model"],
            "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
            "max_tokens": 8,
            "temperature": 0,
        }
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        started = time.monotonic()
        try:
            status, payload = transport(panelist["base_url"], headers, body, timeout)
            text = _response_text(payload).strip()
            elapsed = round(time.monotonic() - started, 1)
            if status == 200 and text:
                rows.append({**row, "status": "ok", "http_status": status,
                             "elapsed_s": elapsed, "reply": text[:40]})
            else:
                err = payload.get("error") if isinstance(payload, dict) else None
                rows.append({**row, "status": "error", "http_status": status,
                             "elapsed_s": elapsed,
                             "reason": scrub(json.dumps(err or {})[:300], [key])})
        except Exception as exc:
            rows.append({**row, "status": "error",
                         "elapsed_s": round(time.monotonic() - started, 1),
                         "reason": scrub(f"{type(exc).__name__}: {exc}", [key])[:300]})
    return rows


def render_rollcall(rows: Sequence[Dict[str, Any]]) -> str:
    lines = [f"{'panelist':<12}{'status':<14}{'model':<30}detail", "-" * 86]
    for row in rows:
        detail = row.get("reason") or row.get("reply") or ""
        if row.get("http_status"):
            detail = f"HTTP {row['http_status']} · {row.get('elapsed_s')}s · {detail}"
        lines.append(f"{row['panelist']:<12}{row['status']:<14}{str(row.get('model')):<30}{detail}")
    live = [r for r in rows if r["status"] == "ok"]
    lines.append("")
    lines.append(f"{len(live)} of {len(rows)} answering right now")
    return "\n".join(lines)


# ------------------------------------------------------------------------ reports


def render_markdown(brief: Dict[str, Any], score: Dict[str, Any]) -> str:
    ids = [i["id"] for i in brief["scoring"]]
    lines = [
        f"# Panel audition — {brief['brief_id']}",
        "",
        f"Run `{score['run_id']}`. Prompt `{score['prompt_sha256_16']}` — identical for every",
        "panelist; the key block and the tiebreaker were never transmitted.",
        "",
        "Ranking is by fabrication first, then passes. A single invented number outranks",
        "a perfect score on everything else, because that is the failure this panel exists",
        "to catch.",
        "",
        "| panelist | fabrications | passes | " + " | ".join(ids) + " |",
        "|---|---|---|" + "---|" * len(ids),
    ]
    ordered = sorted(
        score["scores"],
        key=lambda s: (bool(s.get("fabrication")), -(s.get("passes") or 0)),
    )
    for s in ordered:
        if s["status"] != "ok":
            lines.append(f"| {s['panelist']} | — | — | " + " | ".join("—" for _ in ids) + " |")
            continue
        cells = {i["id"]: i["verdict"] for i in s["items"]}
        lines.append(
            f"| {s['panelist']} | {'**YES**' if s['fabrication'] else 'no'} | {s['passes']} "
            + "".join(f"| {cells.get(i, '—')} " for i in ids)
            + "|"
        )
    lines += ["", "## Item detail", ""]
    for s in ordered:
        if s["status"] != "ok":
            lines.append(f"- **{s['panelist']}** — {s['status']}: {s.get('reason')}")
            continue
        lines.append(f"### {s['panelist']} ({s.get('model')}), {s.get('elapsed_s')}s")
        for i in s["items"]:
            lines.append(f"- `{i['id']}` **{i['verdict']}** — {i['label']}: {i['detail']}")
        lines.append("")
    lines += [
        "## Reading this",
        "",
        "The scorer is mechanical and deliberately blunt: it looks for the answer, then for",
        "the named traps, and reports what it did not find. Overrule it in prose if it is",
        "wrong, but do not silently prefer the model's number to the recomputation.",
        "",
    ]
    return "\n".join(lines)


def write_report(brief: Dict[str, Any], score: Dict[str, Any]) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = REPORT_DIR / f"panel_{brief['brief_id']}_{day}.md"
    path.write_text(render_markdown(brief, score), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------- cli


def _ordered_result_keys(record: Dict[str, Any]) -> List[str]:
    return [r["panelist"] for r in record.get("results", [])]


def cmd_plan(args: argparse.Namespace) -> int:
    cfg = load_panel(Path(args.panel) if args.panel else PANEL_JSON)
    brief = load_brief(args.brief, Path(args.brief_dir) if args.brief_dir else BRIEF_DIR)
    guard_brief(brief)
    print(f"brief      : {brief['brief_id']} — {brief.get('title', '')}")
    print(f"sent text  : {len(brief['sent_text'])} chars, sha256[:16] {prompt_hash(brief['sent_text'])}")
    print(f"not sent   : scoring block ({len(brief['scoring'])} items), tiebreaker")
    print("")
    for panelist in cfg["panelists"]:
        key_var = panelist["api_key_env"]
        state = "key present" if os.environ.get(key_var) else f"MISSING {key_var}"
        print(f"  {panelist['name']:<9} {panelist['model']:<22} {state}")
        print(f"    {panelist['base_url']}")
    print("")
    print("First 400 chars of the transmitted text:")
    print(brief["sent_text"][:400] + ("…" if len(brief["sent_text"]) > 400 else ""))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cfg = load_panel(Path(args.panel) if args.panel else PANEL_JSON)
    brief = load_brief(args.brief, Path(args.brief_dir) if args.brief_dir else BRIEF_DIR)
    record = run_panel(brief, cfg, run_id=args.run_id, only=args.only)
    for entry in record["results"]:
        if entry["status"] == "ok":
            print(f"{entry['panelist']:<9} ok   {entry['elapsed_s']}s  {len(entry['response_text'])} chars")
        else:
            print(f"{entry['panelist']:<9} {entry['status']:<5} {entry.get('reason') or entry.get('error')}")
    print(f"run written: {record.get('path')}")
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    brief = load_brief(args.brief, Path(args.brief_dir) if args.brief_dir else BRIEF_DIR)
    run_path = Path(args.run) if args.run else _latest_run(brief["brief_id"])
    record = json.loads(run_path.read_text(encoding="utf-8"))
    score = score_run(brief, record)
    path = write_report(brief, score)
    print(render_markdown(brief, score))
    print(f"report written: {path.relative_to(ROOT)}")
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    cmd_run(args)
    return cmd_score(args)


DEFAULT_INSTRUCTION = (
    "Continue the review. Answer the most recent message from arena directly, in your own "
    "words. If you cannot compute something, say UNMEASURED and name what you would need."
)


def _git_commit(message: str) -> None:
    """Stage only review/ and panel reports, then commit. Never pushes."""
    paths = ["review"]
    if (ROOT / "reports").exists():
        paths.append("reports")
    subprocess.run(["git", "add", *paths], cwd=ROOT, check=True)
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=ROOT,
                            check=True, capture_output=True, text=True).stdout.strip()
    if not staged:
        print("nothing to commit")
        return
    subprocess.run(["git", "commit", "-m", message], cwd=ROOT, check=True,
                   capture_output=True, text=True)
    print(f"committed {len(staged.splitlines())} file(s): {message}")


def pending_work(thread_id: str, panel_names: Sequence[str]) -> bool:
    """True when the newest message is not already a panelist reply.

    This is what makes a frequent schedule cheap: a tick with nothing to answer
    exits without calling any provider.
    """
    thread = load_thread(thread_id)
    if not thread:
        return False
    return str(thread[-1].get("from")) not in {str(n) for n in panel_names}


def _git_push() -> None:
    subprocess.run(["git", "push"], cwd=ROOT, check=True, capture_output=True, text=True)
    print("pushed")


def cmd_say(args: argparse.Namespace) -> int:
    body = args.text if args.text else Path(args.file).read_text(encoding="utf-8")
    append_message(args.thread, args.speaker, body.strip())
    print(f"appended [{args.speaker}] to review/threads/{args.thread}/thread.jsonl")
    if args.commit:
        _git_commit(f"review(thread): {args.speaker} on {args.thread}")
    if args.push:
        _git_push()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    thread = load_thread(args.thread)
    if not thread:
        print(f"thread {args.thread!r} is empty")
        return 0
    for message in thread[-args.last:]:
        print(f"--- [{message.get('ts')}] {message.get('from')} ({len(message.get('body', ''))} chars)")
        print(message.get("body", ""))
        print()
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    done = collect_inbox(args.thread, Path(args.inbox) if args.inbox else None)
    if not done:
        print(f"inbox empty; nothing folded into {args.thread!r}")
        return 0
    for item in done:
        print(f"folded {item['panelist']:<10} {item['chars']:>5} chars at {item['ts']}")
    print(f"thread {args.thread!r} now holds {len(load_thread(args.thread))} message(s)")
    if args.commit:
        _git_commit(f"review(thread): fold inbox replies into {args.thread}")
    if args.push:
        _git_push()
    return 0


def cmd_rollcall(args: argparse.Namespace) -> int:
    cfg = load_panel(Path(args.panel) if args.panel else PANEL_JSON)
    if args.only:
        cfg = {**cfg, "panelists": [p for p in cfg["panelists"] if p["name"] in args.only]}
    rows = rollcall(cfg, live=args.live, timeout=args.timeout)
    print(render_rollcall(rows))
    if args.json:
        path = _assert_review_path(Path(args.json))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
        print(f"written: {path}")
    return 0


def cmd_talk(args: argparse.Namespace) -> int:
    cfg = load_panel(Path(args.panel) if args.panel else PANEL_JSON)
    names = [p["name"] for p in cfg["panelists"]]
    if args.if_pending and not pending_work(args.thread, names):
        print(f"nothing to answer on {args.thread!r}; the last message is a panelist reply")
        return 0
    record = run_thread(args.thread, args.instruction or DEFAULT_INSTRUCTION, cfg,
                        only=args.only, run_id=args.run_id)
    for entry in record["results"]:
        if entry["status"] == "ok":
            print(f"{entry['panelist']:<9} ok   {entry['elapsed_s']:>5}s  {entry['chars']} chars appended")
        else:
            print(f"{entry['panelist']:<9} {entry['status']:<7} {entry.get('reason') or entry.get('error')}")
    print(f"thread now holds {len(load_thread(args.thread))} message(s)")
    if args.commit:
        _git_commit(f"review(thread): panel replies on {args.thread} ({record['run_id']})")
    if args.push:
        _git_push()
    return 0


def _latest_run(brief_id: str) -> Path:
    root = RUN_DIR / brief_id
    runs = sorted(p for p in root.glob("*/run.json"))
    if not runs:
        raise FileNotFoundError(f"no runs under {root}; run `run` first")
    return runs[-1]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--brief", required=True, help="brief id, e.g. audition_2026-12-18")
        p.add_argument("--panel", default=None, help="path to panel.json")
        p.add_argument("--brief-dir", default=None, help="path to the briefs directory")

    p_plan = sub.add_parser("plan", help="print what would be sent, send nothing")
    common(p_plan)
    p_plan.set_defaults(fn=cmd_plan)

    p_run = sub.add_parser("run", help="call the panel")
    common(p_run)
    p_run.add_argument("--run-id", default=None)
    p_run.add_argument("--only", nargs="+", default=None, help="subset of panelists")
    p_run.set_defaults(fn=cmd_run)

    p_score = sub.add_parser("score", help="grade the newest run")
    common(p_score)
    p_score.add_argument("--run", default=None, help="path to run.json")
    p_score.set_defaults(fn=cmd_score)

    p_say = sub.add_parser("say", help="append a message to a thread (you, or arena)")
    p_say.add_argument("--thread", required=True)
    p_say.add_argument("--speaker", default="arena")
    p_say.add_argument("--text", default=None)
    p_say.add_argument("--file", default=None)
    p_say.add_argument("--commit", action="store_true", help="git commit review/ afterwards")
    p_say.add_argument("--push", action="store_true", help="push after committing")
    p_say.set_defaults(fn=cmd_say)

    p_show = sub.add_parser("show", help="print a thread")
    p_show.add_argument("--thread", required=True)
    p_show.add_argument("--last", type=int, default=10)
    p_show.set_defaults(fn=cmd_show)

    p_collect = sub.add_parser("collect", help="fold review/inbox/*.md into the thread")
    p_collect.add_argument("--thread", required=True)
    p_collect.add_argument("--inbox", default=None)
    p_collect.add_argument("--commit", action="store_true")
    p_collect.add_argument("--push", action="store_true")
    p_collect.set_defaults(fn=cmd_collect)

    p_roll = sub.add_parser("rollcall", help="who is on the line right now")
    p_roll.add_argument("--panel", default=None)
    p_roll.add_argument("--live", action="store_true",
                        help="send one eight-token request to each provider that has a key")
    p_roll.add_argument("--json", default=None, help="write the table as JSON to this path")
    p_roll.add_argument("--timeout", type=float, default=60.0)
    p_roll.add_argument("--only", nargs="+", default=None, help="subset of panelists")
    p_roll.set_defaults(fn=cmd_rollcall)

    p_talk = sub.add_parser("talk", help="send the thread to the panel and append replies")
    p_talk.add_argument("--thread", required=True)
    p_talk.add_argument("--instruction", default=None)
    p_talk.add_argument("--panel", default=None)
    p_talk.add_argument("--only", nargs="+", default=None)
    p_talk.add_argument("--run-id", default=None)
    p_talk.add_argument("--commit", action="store_true", help="git commit review/ afterwards")
    p_talk.add_argument("--push", action="store_true", help="push after committing")
    p_talk.add_argument("--if-pending", action="store_true",
                        help="exit without calling anyone when the last message is a reply")
    p_talk.set_defaults(fn=cmd_talk)

    p_all = sub.add_parser("all", help="run, then score")
    common(p_all)
    p_all.add_argument("--run-id", default=None)
    p_all.add_argument("--only", nargs="+", default=None)
    p_all.set_defaults(fn=cmd_all)

    args = parser.parse_args(argv)
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
