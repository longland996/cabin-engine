"""Refusal log: executor refusal/timeout/pass trace.

Append-only JSONL at <datadir>/refusal_log.jsonl. The log is a
ledger for the orchestrator's pass-rate discipline only: it never
enters verify findings, snapshots, or any gate. Works on any
datadir; a missing file lists as empty.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

OUTCOMES = ("refused", "passed", "timeout")


def _log_path(datadir):
    return Path(datadir) / "refusal_log.jsonl"


def run_refusal_log(
    datadir, segment, step, channel, attempt, outcome,
    files_read=None, note=None,
):
    if outcome not in OUTCOMES:
        from engine.errors import EngineError

        raise EngineError(
            "usage", "outcome must be one of %s" % (", ".join(OUTCOMES))
        )
    if isinstance(files_read, str):
        files = [item.strip() for item in files_read.split(",") if item.strip()]
    elif files_read:
        files = [str(item) for item in files_read]
    else:
        files = []
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "segment": segment,
        "step": step,
        "channel": channel,
        "attempt": int(attempt),
        "outcome": outcome,
        "files_read": files,
        "note": note or "",
    }
    path = _log_path(datadir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"entry": entry, "path": str(path)}, {}, None


def run_refusal_list(datadir, segment=None, since=None):
    entries = []
    path = _log_path(datadir)
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if segment is not None and entry.get("segment") != segment:
                continue
            if since is not None and str(entry.get("ts") or "")[:10] < since:
                continue
            entries.append(entry)
    total = len(entries)
    refused = sum(1 for e in entries if e.get("outcome") == "refused")
    summary = {
        "by_outcome": dict(Counter(e.get("outcome") for e in entries)),
        "by_step": dict(Counter(e.get("step") for e in entries)),
        "by_channel": dict(Counter(e.get("channel") for e in entries)),
        "refusal_rate": (refused / total) if total else 0,
    }
    return {"entries": entries, "summary": summary}, {}, None
