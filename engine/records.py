"""Typed record store (v1.80 warm layer) and cold-layer audit trails.

Storage is three layers. The cold layer (`audit/`) is append-only and
never read wholesale: `audit/replans.json` carries every replan record
(formerly the cockpit's `replans` list) and `audit/update_log/<id>.jsonl`
carries cockpit log rows (formerly `update_log`). The warm layer
(`records/`) holds one append-only JSONL store per character plus
`records/index.json`, a key-only index (no body text). Records are born
with structured keys — owner, type, counterpart, date, segment,
channels, mechanism families, status — so package assembly can *push*
selected records into fixed seats by index query instead of dumping a
character's whole history into every derivation package. The index is
the status authority: superseding a record rewrites only its index
entry; the JSONL line itself is immutable.

A dataset without `records/index.json` is pre-v1.80 format: every query
returns empty and the seats render explicitly empty.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from engine import config as config_mod
from engine.errors import EngineError
from engine.store import read_json_optional, relpath

RECORD_TYPES = (
    "experience",
    "outlook",
    "day_reflection",
    "plan",
    "state_change",
)
PERCEPTIONS = ("experienced", "told", "inferred")
INDEX_KEYS = (
    "id",
    "character",
    "type",
    "counterpart",
    "date",
    "segment_id",
    "status",
    "gist",
    "channels",
    "mechanism_families",
    "pinned",
    "perception",
)
RECORD_KEYS = INDEX_KEYS + ("text", "source")


def store_present(paths):
    return paths.records_index.is_file()


def empty_index():
    return {"version": 1, "seq": {}, "records": []}


def load_index(paths):
    """The key index, or None on a pre-v1.80 dataset."""
    if not paths.records_index.is_file():
        return None
    doc = read_json_optional(paths.records_index)
    if not isinstance(doc, dict) or not isinstance(doc.get("records"), list):
        raise EngineError("invalid_records", "records/index.json is malformed")
    return doc


def _read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def read_records(paths, character_id):
    """All full records of one character, index status overlaid."""
    rows = _read_jsonl(paths.record_file(character_id))
    index = load_index(paths)
    if index is not None:
        status = {e["id"]: e.get("status") for e in index["records"]}
        for row in rows:
            if row.get("id") in status:
                row["status"] = status[row["id"]]
    return rows


def memory_view(paths, character_id):
    """The legacy `memory` list as a derived view of the record store.

    Archived refs of the form `<CID>:memory:<index>` (and time refs)
    resolve against this view: record order is append-only, so index
    i is the (i+1)-th record forever.  The view is computed in memory
    only; character files never carry it.
    """
    return [
        {"time": record.get("date"), "text": record.get("text") or ""}
        for record in read_records(paths, character_id)
    ]


def attach_memory_view(paths, character_id, character):
    if isinstance(character, dict) and character.get("records"):
        character["memory"] = memory_view(paths, character_id)
    return character


def attach_memory_views(paths, characters):
    for cid, character in (characters or {}).items():
        attach_memory_view(paths, cid, character)
    return characters


def get_record(paths, record_id):
    index = load_index(paths)
    if index is None:
        return None
    for entry in index["records"]:
        if entry.get("id") == record_id:
            for row in _read_jsonl(paths.record_file(entry["character"])):
                if row.get("id") == record_id:
                    row["status"] = entry.get("status")
                    return row
            return None
    return None


def validate_record_fields(record, what="record", code="invalid_records"):
    """Shape-check the key fields of one record (id may be absent)."""
    from engine.schema import nonempty_text, require_list, require_object

    require_object(record, what, code=code)
    if record.get("type") not in RECORD_TYPES:
        raise EngineError(
            code,
            "%s.type must be one of %s" % (what, ", ".join(RECORD_TYPES)),
        )
    nonempty_text(record.get("character"), "%s.character" % what, code=code)
    nonempty_text(record.get("text"), "%s.text" % what, code=code)
    counterpart = record.get("counterpart")
    if counterpart is not None:
        nonempty_text(counterpart, "%s.counterpart" % what, code=code)
    for key in ("channels", "mechanism_families"):
        rows = require_list(record.get(key) or [], "%s.%s" % (what, key), code=code)
        for item in rows:
            nonempty_text(item, "%s.%s[]" % (what, key), code=code)
    perception = record.get("perception")
    if perception is not None and perception not in PERCEPTIONS:
        raise EngineError(
            code,
            "%s.perception must be one of %s" % (what, ", ".join(PERCEPTIONS)),
        )
    return True


def _index_entry(record):
    entry = {key: copy.deepcopy(record.get(key)) for key in INDEX_KEYS}
    entry["counterpart"] = record.get("counterpart")
    entry["pinned"] = bool(record.get("pinned"))
    entry["perception"] = record.get("perception")
    entry["gist"] = record.get("gist") or ""
    return entry


def stage_appends(tx, paths, new_records, status_updates=None):
    """Assign ids and stage JSONL + index writes for new records.

    `new_records` are field dicts without `id`. `status_updates`
    ({record_id: status}) is folded into the same index write, so a
    supersede and an append can land in one transaction. Returns the
    stored records (with ids) in input order. All writes go through
    the caller's transaction, so a rejected operation leaves no trace.
    """
    if not new_records and not status_updates:
        return []
    index = load_index(paths) or empty_index()
    if status_updates:
        seen = set()
        for entry in index["records"]:
            if entry.get("id") in status_updates:
                entry["status"] = status_updates[entry["id"]]
                seen.add(entry["id"])
        missing = [rid for rid in status_updates if rid not in seen]
        if missing:
            raise EngineError(
                "invalid_records", "unknown record id(s): %s" % ", ".join(missing)
            )
    seq = dict(index.get("seq") or {})
    by_character = {}
    for record in new_records:
        validate_record_fields(record)
        by_character.setdefault(record["character"], []).append(record)
    stored = []
    for character_id, rows in by_character.items():
        path = paths.record_file(character_id)
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        lines = []
        for record in rows:
            n = int(seq.get(character_id) or 0) + 1
            seq[character_id] = n
            full = {key: copy.deepcopy(record.get(key)) for key in RECORD_KEYS if key in record}
            full["id"] = "R-%s-%06d" % (character_id, n)
            full.setdefault("counterpart", None)
            full.setdefault("channels", [])
            full.setdefault("mechanism_families", [])
            full.setdefault("status", "active")
            full.setdefault("gist", (full.get("text") or "")[:80])
            full.setdefault("pinned", False)
            full.setdefault("perception", None)
            if "items" in record:
                full["items"] = copy.deepcopy(record["items"])
            # v1.84: a structured outlook record carries its lessons
            # and next_step as fields, not prose; the outlook_latest
            # seat renders them and pushed_response binds to them.
            if "lessons" in record:
                full["lessons"] = copy.deepcopy(record["lessons"])
            if "next_step" in record:
                full["next_step"] = copy.deepcopy(record["next_step"])
            lines.append(json.dumps(full, ensure_ascii=False))
            index["records"].append(_index_entry(full))
            stored.append(full)
        text = existing
        if text and not text.endswith("\n"):
            text += "\n"
        text += "".join(line + "\n" for line in lines)
        tx.write_text(relpath("records", "%s.jsonl" % character_id), text)
    index["seq"] = seq
    tx.write_json("records/index.json", index)
    return stored


def stage_status_updates(tx, paths, updates):
    """Stage index status changes ({record_id: new_status})."""
    if not updates:
        return
    index = load_index(paths)
    if index is None:
        raise EngineError("invalid_records", "no record store to update")
    seen = set()
    for entry in index["records"]:
        if entry.get("id") in updates:
            entry["status"] = updates[entry["id"]]
            seen.add(entry["id"])
    missing = [rid for rid in updates if rid not in seen]
    if missing:
        raise EngineError(
            "invalid_records", "unknown record id(s): %s" % ", ".join(missing)
        )
    tx.write_json("records/index.json", index)


# ---------------------------------------------------------------- queries
# Every query reads the index only; body text is fetched per hit.


def _entries(paths, character_id):
    index = load_index(paths)
    if index is None:
        return []
    return [e for e in index["records"] if e.get("character") == character_id]


def _fetch(paths, entry):
    if entry is None:
        return None
    return get_record(paths, entry["id"])


def latest_entry(paths, character_id, record_type, status=None):
    found = None
    for entry in _entries(paths, character_id):
        if entry.get("type") != record_type:
            continue
        if status is not None and entry.get("status") != status:
            continue
        found = entry
    return found


def build_seats(paths, character_id, participants, cockpit=None):
    """The fixed package seats for one participant (consumption contract).

    Seats are always present; an empty seat is an explicit null / [].
    History reaches a derivation package only through these seats.
    """
    others = [str(p) for p in (participants or []) if str(p) != str(character_id)]
    protagonist = config_mod.protagonist_id(paths)
    if str(character_id) == protagonist:
        main_counterpart = others[0] if others else None
    elif protagonist in others:
        main_counterpart = protagonist
    else:
        main_counterpart = others[0] if others else None

    reflection = None
    entry = latest_entry(paths, character_id, "day_reflection", status="active")
    if entry is not None:
        full = _fetch(paths, entry)
        if full is not None:
            reflection = {
                "id": full["id"],
                "date": full.get("date"),
                "segment_id": full.get("segment_id"),
                "gist": full.get("gist"),
                "items": copy.deepcopy(full.get("items") or []),
            }

    outlook = None
    entry = latest_entry(paths, character_id, "outlook")
    if entry is not None and entry.get("status") != "superseded":
        full = _fetch(paths, entry)
        if full is not None:
            if isinstance(full.get("next_step"), dict):
                # v1.84 structured outlook: the seat pushes the
                # split cells (lessons / next_step / gist), never
                # the prose body.
                outlook = {
                    "id": full["id"],
                    "date": full.get("date"),
                    "segment_id": full.get("segment_id"),
                    "lessons": full.get("lessons"),
                    "next_step": copy.deepcopy(full.get("next_step")),
                    "gist": full.get("gist"),
                }
            else:
                # Legacy prose outlook: metadata only. The full text
                # stays in the store for deep retrieval; it no longer
                # rides into packages (seat granularity, v1.84).
                outlook = {
                    "id": full["id"],
                    "date": full.get("date"),
                    "segment_id": full.get("segment_id"),
                    "gist": full.get("gist"),
                }

    commitments = []
    for e in _entries(paths, character_id):
        if e.get("type") == "plan" and e.get("status") == "open":
            if e.get("counterpart") in others:
                full = _fetch(paths, e)
                if full is not None:
                    commitments.append(
                        {
                            "id": full["id"],
                            "counterpart": full.get("counterpart"),
                            "date": full.get("date"),
                            "text": full.get("text"),
                        }
                    )

    recent = []
    if main_counterpart is not None:
        matches = [
            e
            for e in _entries(paths, character_id)
            if e.get("type") == "experience" and e.get("counterpart") == main_counterpart
        ]
        # v1.84 seat granularity: the seat pushes keys + gist only.
        # The full play-by-play text stays in the record store for
        # deep retrieval and never rides into a derivation package —
        # a previous segment's complete route must not be handed to
        # the next segment's derivation as its script. A record with
        # no gist renders metadata only.
        for e in matches[-3:]:
            recent.append(
                {
                    "id": e.get("id"),
                    "date": e.get("date"),
                    "segment_id": e.get("segment_id"),
                    "type": e.get("type"),
                    "counterpart": e.get("counterpart"),
                    "gist": e.get("gist") or "",
                }
            )
        recent.reverse()

    seats = {
        "reflection_yesterday": reflection,
        "outlook_latest": outlook,
        "open_commitments": commitments,
        "counterpart_recent": recent,
        "self_layers": None,
    }

    if cockpit is not None:
        longterm = cockpit.get("longterm_memory") or {}
        people_all = longterm.get("people") or {}
        people = {
            other: copy.deepcopy(people_all[other])
            for other in others
            if other in people_all
        }
        pinned = []
        for other in others:
            matches = [
                e
                for e in _entries(paths, character_id)
                if e.get("counterpart") == other and e.get("pinned")
            ]
            for e in matches[-3:]:
                full = _fetch(paths, e)
                if full is not None:
                    pinned.append(
                        {
                            "id": full["id"],
                            "counterpart": other,
                            "date": full.get("date"),
                            "text": full.get("text"),
                        }
                    )
        seats["self_layers"] = {
            "active_factors": copy.deepcopy(cockpit.get("active_factors") or []),
            "feeling": copy.deepcopy(longterm.get("feeling")),
            "people": people,
            "pinned": pinned[:3],
        }
    return seats


def mandatory_response_refs(seats):
    """The refs an actor's first-grain intent must answer (v1.84).

    The consumption contract used to rest on citation discipline:
    pushed records were consumed only if the executor chose to cite
    them, and two production segments in a row consumed none. The
    pushed_response gate makes consumption a record shape instead:
    every day_reflection sub-item pushed into this actor's seat, plus
    the structured outlook's next_step (cited by its record id), is a
    mandatory ref the first-grain intent must respond to item by
    item. A legacy prose outlook carries no next_step cell and so
    creates no obligation.
    """
    refs = []
    seats = seats or {}
    reflection = seats.get("reflection_yesterday")
    if isinstance(reflection, dict):
        for item in reflection.get("items") or []:
            if isinstance(item, dict) and item.get("id"):
                refs.append(str(item["id"]))
    outlook = seats.get("outlook_latest")
    if isinstance(outlook, dict) and isinstance(outlook.get("next_step"), dict):
        if outlook.get("id"):
            refs.append(str(outlook["id"]))
    return refs


def seat_record_ids(seats):
    """Every record id rendered into a seats block (for basis_refs)."""
    ids = set()

    def walk(node):
        if isinstance(node, dict):
            rid = node.get("id")
            if isinstance(rid, str) and rid.startswith("R-"):
                ids.add(rid)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(seats or {})
    return ids


# ------------------------------------------------------- cold layer: logs


def append_update_log(datadir, character_id, entry):
    """Append one cockpit log row to the cold-layer JSONL store.

    Best-effort like the audit log: the cold layer is a retrieval
    source, never a gate, so a failed append must not fail a close.
    """
    from pathlib import Path

    path = Path(datadir) / "audit" / "update_log" / ("%s.jsonl" % character_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_update_log(paths, character_id):
    return _read_jsonl(paths.audit_update_log(character_id))


def read_replans(paths, character_id=None):
    """The replan record list: audit store first, legacy cockpit fallback."""
    doc = read_json_optional(paths.audit_replans)
    if isinstance(doc, dict) and isinstance(doc.get("replans"), list):
        return doc["replans"]
    if isinstance(doc, list):
        return doc
    if character_id is not None:
        cockpit = read_json_optional(paths.protagonist_compartment(character_id))
        if isinstance(cockpit, dict) and isinstance(cockpit.get("replans"), list):
            return cockpit["replans"]
    return []
