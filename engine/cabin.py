"""the protagonist cabin subject channel (v2.0, user rulings 2026-12-17).

The cabin is the protagonist herself, one subject: grain intents, closing
three-grid writebacks and frontend dialogue replies are all derived
by the cabin. This module owns the two program surfaces that make
that enforceable rather than honor-system:

1. The encapsulation lock (``cabin_lock.json``). While the cabin is
   working on one task the entrance is closed: dispatchers (patrol,
   frontend) check the lock before sending and queue outside while
   it is held. The lock carries a task marker
   {task_id, purpose: intent|writeback|dialogue, segment, grain,
   sent_at, expires_at}; returns are matched by marker so a
   dialogue reply can never be mistaken for an intent return.
   An expired lock is force-opened with a durable trace in
   ``cabin_lock_history.jsonl`` (timeout/refusal must never stall
   the line). Granularity is the dispatcher's discipline (escalated
   segments segment-level, daily segments task-level, sealed at
   generation seal); the engine only enforces one holder at a time.

2. The dialogue memory channel (``dialogue.json``). A dialogue round
   is recorded as the protagonist memory: {id, game_time, user_text, protagonist_reply,
   segment_ref?}. Dialogue enters memory only — recording never
   writes params. Recent entries are injected into the protagonist derivation
   packages, time-stamped, and only into grains that start after
   the dialogue's game time. Her words are memory of what was said,
   never world facts; the fact ledger is untouched by dialogue.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.errors import EngineError
from engine.store import Paths, Transaction, now_iso, read_json_optional

PURPOSES = ("intent", "writeback", "dialogue")
LOCK_REL = "cabin_lock.json"
LOCK_HISTORY_REL = "cabin_lock_history.jsonl"
DIALOGUE_REL = "dialogue.json"
DIALOGUE_VERSION = "2.0"
# How many recent dialogue entries a derivation package carries.
PACKAGE_DIALOGUE_LIMIT = 10
DEFAULT_TTL_MINUTES = 10


def _parse_time(text):
    if not isinstance(text, str) or not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _now():
    return datetime.now(timezone.utc).astimezone()


# ---------------------------------------------------------------- lock

def load_lock(paths):
    doc = read_json_optional(paths.root / LOCK_REL)
    if not isinstance(doc, dict) or not doc.get("task_id"):
        return None
    return doc


def lock_expired(lock, now=None):
    if lock is None:
        return False
    expires = _parse_time(lock.get("expires_at"))
    if expires is None:
        return True
    return (now or _now()) >= expires


def _append_history(paths, tx, event):
    history_path = paths.root / LOCK_HISTORY_REL
    existing = ""
    if history_path.is_file():
        existing = history_path.read_text(encoding="utf-8")
    line = json.dumps(event, ensure_ascii=False)
    tx.write_text(LOCK_HISTORY_REL, existing + line + "\n")


def _force_open(paths, tx, lock, reason, now):
    _append_history(paths, tx, {
        "event": "force_open",
        "reason": reason,
        "at": now.isoformat(timespec="seconds"),
        "lock": lock,
    })
    tx.delete(LOCK_REL)


def run_cabin_lock_status(datadir):
    paths = Paths(datadir)
    lock = load_lock(paths)
    if lock is None:
        return {"locked": False}, {}, None
    return {
        "locked": True,
        "expired": lock_expired(lock),
        "lock": lock,
    }, {}, None


def run_cabin_acquire(datadir, purpose, segment=None, grain=None,
                      ttl_minutes=DEFAULT_TTL_MINUTES, holder=None):
    if purpose not in PURPOSES:
        raise EngineError(
            "usage", "cabin purpose must be one of %s" % (PURPOSES,))
    paths = Paths(datadir)
    now = _now()
    lock = load_lock(paths)
    tx = Transaction(datadir)
    if lock is not None:
        if not lock_expired(lock, now):
            return {
                "acquired": False,
                "locked": True,
                "lock": lock,
            }, {}, None
        _force_open(paths, tx, lock, "expired", now)
    sent_at = now.isoformat(timespec="seconds")
    seed = "|".join([purpose, str(segment), str(grain), sent_at,
                     now_iso()])
    task_id = "cabin-%s-%s" % (
        purpose, hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12])
    new_lock = {
        "task_id": task_id,
        "purpose": purpose,
        "segment": segment,
        "grain": grain,
        "holder": holder,
        "sent_at": sent_at,
        "expires_at": (now + timedelta(minutes=ttl_minutes)).isoformat(
            timespec="seconds"),
    }
    tx.write_json(LOCK_REL, new_lock)
    hashes = tx.commit()
    return {"acquired": True, "locked": True, "lock": new_lock}, hashes, None


def run_cabin_release(datadir, task_id):
    paths = Paths(datadir)
    lock = load_lock(paths)
    if lock is None:
        return {"released": False, "locked": False}, {}, None
    if lock.get("task_id") != task_id:
        raise EngineError(
            "cabin_lock_mismatch",
            "lock held by %s, release attempted for %s"
            % (lock.get("task_id"), task_id))
    tx = Transaction(datadir)
    _append_history(paths, tx, {
        "event": "release",
        "at": _now().isoformat(timespec="seconds"),
        "lock": lock,
    })
    tx.delete(LOCK_REL)
    hashes = tx.commit()
    return {"released": True, "locked": False}, hashes, None


def run_cabin_force_open(datadir, reason):
    paths = Paths(datadir)
    lock = load_lock(paths)
    if lock is None:
        return {"forced": False, "locked": False}, {}, None
    tx = Transaction(datadir)
    _force_open(paths, tx, lock, reason or "manual", _now())
    hashes = tx.commit()
    return {"forced": True, "locked": False, "was": lock}, hashes, None


# ------------------------------------------------------------- dialogue

def load_dialogue(paths):
    doc = read_json_optional(paths.root / DIALOGUE_REL)
    if not isinstance(doc, dict):
        return {"version": DIALOGUE_VERSION, "entries": []}
    entries = doc.get("entries")
    if not isinstance(entries, list):
        entries = []
    return {"version": doc.get("version") or DIALOGUE_VERSION,
            "entries": entries}


def validate_dialogue_entry(entry, what="dialogue entry"):
    if not isinstance(entry, dict):
        raise EngineError("invalid_dialogue", "%s is not an object" % what)
    game_time = entry.get("game_time")
    if _parse_time(game_time) is None:
        raise EngineError(
            "invalid_dialogue",
            "%s game_time must be an ISO timestamp" % what)
    for key in ("user_text", "protagonist_reply"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise EngineError(
                "invalid_dialogue", "%s %s must be non-empty text"
                % (what, key))
    segment_ref = entry.get("segment_ref")
    if segment_ref is not None and not isinstance(segment_ref, str):
        raise EngineError(
            "invalid_dialogue", "%s segment_ref must be a string" % what)
    # v2.1 label surface: cabin reply carries labels; program
    # registers by label, never parses the prose.
    labels = entry.get("labels")
    if labels is not None:
        if not isinstance(labels, dict):
            raise EngineError("invalid_dialogue", "%s labels must be an object" % what)
        if labels.get("grade") not in (1, 2, 3, None):
            raise EngineError("invalid_dialogue", "%s labels.grade must be 1/2/3" % what)
        if labels.get("choice") not in ("accept", "refuse", "defer", "promise", None):
            raise EngineError(
                "invalid_dialogue",
                "%s labels.choice must be accept/refuse/defer/promise" % what)
        if labels.get("concrete_behavior") not in (True, False, None):
            raise EngineError(
                "invalid_dialogue",
                "%s labels.concrete_behavior must be boolean" % what)
        labels = {k: labels.get(k) for k in ("grade", "choice", "concrete_behavior")}
    return {
        "game_time": game_time,
        "user_text": entry["user_text"],
        "protagonist_reply": entry["protagonist_reply"],
        "segment_ref": segment_ref,
        "labels": labels,
    }


def run_dialogue_record(datadir, payload_path):
    paths = Paths(datadir)
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    entry = validate_dialogue_entry(payload)
    doc = load_dialogue(paths)
    seq = len(doc["entries"]) + 1
    entry = dict(entry)
    entry["id"] = "dlg-%04d" % seq
    entry["recorded_at"] = _now().isoformat(timespec="seconds")
    # Stable field order for the stored record.
    stored = {
        "id": entry["id"],
        "game_time": entry["game_time"],
        "user_text": entry["user_text"],
        "protagonist_reply": entry["protagonist_reply"],
        "segment_ref": entry["segment_ref"],
        "labels": entry.get("labels"),
        "recorded_at": entry["recorded_at"],
    }
    doc["entries"].append(stored)
    tx = Transaction(datadir)
    tx.write_json(DIALOGUE_REL, doc)
    hashes = tx.commit()
    # Dialogue enters memory only: params are never written here.
    return {"recorded": stored, "entries": len(doc["entries"])}, hashes, None


def run_dialogue_list(datadir, limit=20):
    paths = Paths(datadir)
    doc = load_dialogue(paths)
    entries = doc["entries"][-limit:] if limit else doc["entries"]
    return {"entries": entries, "total": len(doc["entries"])}, {}, None


def dialogue_memory_for_grain(paths, segment, grain_no,
                              limit=PACKAGE_DIALOGUE_LIMIT):
    """Recent dialogue entries visible to one grain of a segment.

    An entry enters only grains that start after the dialogue's
    game time, so a conversation can never influence a grain that
    covers an earlier moment. Grains are fifths of the segment.
    """
    doc = load_dialogue(paths)
    if not doc["entries"]:
        return []
    start = _parse_time(segment.get("start"))
    end = _parse_time(segment.get("end"))
    if start is None or end is None or end <= start:
        grain_start = start
    else:
        grain_start = start + (end - start) * (grain_no - 1) / 5
    visible = []
    for entry in doc["entries"]:
        if not isinstance(entry, dict):
            continue
        when = _parse_time(entry.get("game_time"))
        if when is None:
            continue
        if grain_start is not None and when >= grain_start:
            continue
        visible.append({
            "id": entry.get("id"),
            "game_time": entry.get("game_time"),
            "user_text": entry.get("user_text"),
            "protagonist_reply": entry.get("protagonist_reply"),
        })
    return visible[-limit:]


def dialogue_findings(paths):
    """Verify surface: malformed dialogue records, duplicate ids."""
    findings = []
    doc_path = paths.root / DIALOGUE_REL
    if not doc_path.is_file():
        return findings
    try:
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [{
            "kind": "invalid_dialogue",
            "path": DIALOGUE_REL,
            "detail": "dialogue.json unreadable: %s" % e,
        }]
    entries = doc.get("entries") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        return [{
            "kind": "invalid_dialogue",
            "path": DIALOGUE_REL,
            "detail": "dialogue.json entries is not a list",
        }]
    seen = set()
    for entry in entries:
        try:
            validate_dialogue_entry(entry)
        except EngineError as e:
            findings.append({
                "kind": "invalid_dialogue",
                "path": DIALOGUE_REL,
                "detail": e.detail,
            })
            continue
        entry_id = entry.get("id")
        if entry_id in seen:
            findings.append({
                "kind": "invalid_dialogue",
                "path": DIALOGUE_REL,
                "detail": "duplicate dialogue id %s" % entry_id,
            })
        seen.add(entry_id)
    return findings
