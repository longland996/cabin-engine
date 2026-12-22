"""Persistent protagonist cockpit (one record per protagonist).

The per-segment derivation ledger stays at
`work/<segment>/compartments/<id>.json` (`ledger`, `drives`,
`frozen_beats`). This module is the other file: `compartments/<id>.json`
at the data root. Segment close and `compartment touch` write that
file. Direction input assembly reads it. A dataset with no such file
is old format and is exempt.

Fact text stays in `world.json` and segment archives. The cockpit
stores refs, the protagonist understanding, and the protagonist calculation.
"""

from __future__ import annotations

import copy
import re

from engine import config as config_mod
from engine.errors import EngineError
from engine.schema import (
    STATE_PARTS,
    appointment_ref_key,
    canonical_json,
    entry_claims_fulfilled,
    nonempty_text,
    require_list,
    require_object,
)
from engine.store import read_json, read_json_optional, sha256_text


COCKPIT_KEYS = (
    "character_id",
    "current_situation",
    "deliberation_lines",
    "action_claims",
)
# v1.80 layer keys: the protagonist's working memory. `longterm_memory.
# people` holds one compressed snapshot per person (latest only, 300
# chars hard cap) and `longterm_memory.feeling` the protagonist latest feeling
# snapshot. These two layers replace the old wholesale history dumps
# as what derivation is fed.
# v1.83: `active_factors` is a rolling queue, not a seam-regenerated
# window: every segment close files a `factor_update` cell, the engine
# matches by key (counterpart + category), moves the touched entry to
# the tail, and evicts from the head past the cap of 5 — an evicted
# unresolved entry is first copied into deliberation_lines (source
# factor_rolloff). People snapshots follow the sedimentation rule and
# must cite basis record ids; the feeling snapshot is a hard close
# gate (missing / empty / verbatim carry-over is refused).
LAYER_KEYS = ("active_factors", "longterm_memory")
# Layer characters come from config.layer_characters (see
# engine.config.layer_characters); no identity is baked in.
ACTIVE_FACTOR_KEYS = ("id", "key", "text", "source_records", "last_touched")
FACTOR_KEY_KEYS = ("counterpart", "category")
FACTOR_CATEGORIES = ("unresolved", "state", "aftermath", "relation", "decision", "structure")
PEOPLE_SNAPSHOT_KEYS = ("text", "updated", "basis")
FEELING_KEYS = ("text", "updated")
ACTIVE_FACTOR_LIMIT = 5
PEOPLE_SNAPSHOT_LIMIT = 300
FACTOR_TEXT_LIMIT = 200
FEELING_TEXT_LIMIT = 150
# Pre-v1.80 keys: accepted (and shape-checked) on stored records so old
# datasets keep validating, but new writebacks never emit them — the
# replan list lives in audit/replans.json, log rows in
# audit/update_log/<id>.jsonl, and the protagonist models of others in
# longterm_memory.people.
LEGACY_COCKPIT_KEYS = ("models_of_others", "update_log", "replans")
SITUATION_KEYS = (
    "as_of_world_version",
    "fact_refs",
    "understanding",
    "calculation",
)
WORLD_FACT_KEYS = ("kind", "character_id", "part", "digest")
ARCHIVE_FACT_KEYS = ("kind", "segment_id")
LINE_KEYS = ("id", "topic", "status", "content", "updated_at", "evidence_refs")
LINE_STATUSES = ("open", "advanced", "closed")
MODEL_KEYS = ("character_id", "model", "evidence", "source")
# Character-archive fields. An entry that carries any of these is the protagonist
# model and the other person's file written into one object.
ARCHIVE_MIX_KEYS = (
    "profile",
    "psych_state",
    "relations",
    "memory",
    "params",
    "archive",
    "character_file",
    "their_state",
    "their_archive",
)
LOG_KEYS = ("time", "trigger", "summary")
LOG_TRIGGERS = ("segment_close", "frontend_exchange", "perturbation", "replan")
OPTIONAL_COCKPIT_KEYS = ("behavior_claims", "narrative_digest")
TOUCH_TRIGGERS = ("frontend_exchange", "perturbation")
WRITEBACK_KEYS = (
    "understanding",
    "calculation",
    "deliberation_lines",
    "models_of_others",
    "archive_refs",
    "action_claims",
    "behavior_claims",
    "narrative_digest",
    "feeling_snapshot",
    "people_snapshot_updates",
    "factor_update",
    "summary",
    "time",
)
ACTION_VERBS = ("call", "invite", "depart")
ACTION_CLAIM_KEYS = (
    "id",
    "verb",
    "summary",
    "counterparties",
    "compartment_settlement",
    "counterparty_settlements",
    "reported_complete",
)
SETTLEMENT_KEYS = ("settled", "at", "ref")
COUNTERPARTY_KEYS = ("character_id", "settled", "ref")
RESOLVED_APPOINTMENT_STATUSES = ("fulfilled", "unfulfilled", "void")
EVIDENCE_KINDS = ("appointment", "unresolved", "anomaly")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_CLOSE_REQUIRED = (
    "understanding",
    "calculation",
    "deliberation_lines",
    "summary",
    "time",
)
_CREATE_REQUIRED = (
    "understanding",
    "calculation",
    "deliberation_lines",
)


def cockpit_checksum(record):
    """SHA-256 of the cockpit record in canonical JSON."""
    return sha256_text(canonical_json(record))


def iter_cockpit_files(paths):
    """`(character_id, path)` for every root cockpit file, sorted by id.

    An absent directory is old format: no rows.
    """
    folder = paths.protagonist_compartments
    if not folder.is_dir():
        return []
    rows = []
    for path in sorted(folder.glob("*.json")):
        if path.is_file():
            rows.append((path.stem, path))
    return rows


def read_cockpit(paths, character_id):
    """Return the stored cockpit, or None when the file is absent.

    A present file that fails the shape check raises.
    """
    path = paths.protagonist_compartment(character_id)
    if not path.is_file():
        return None
    record = read_json(path)
    validate_stored_cockpit(record, character_id)
    return record


def is_layers_cockpit(record):
    """A layers-only cockpit (a layer character's shape): long-term layers and
    the digest, without the full situation machinery. Since v1.83 a
    layers cockpit may also carry deliberation_lines — that is where
    an evicted unresolved factor lands (factor_rolloff handoff)."""
    return (
        isinstance(record, dict)
        and "longterm_memory" in record
        and "current_situation" not in record
    )


def validate_factor_key(key, label, code="invalid_compartment"):
    require_object(key, label, code=code)
    extra = [k for k in key if k not in FACTOR_KEY_KEYS]
    missing = [k for k in FACTOR_KEY_KEYS if k not in key]
    if missing or extra:
        raise EngineError(
            code, "%s keys must be %s" % (label, ", ".join(FACTOR_KEY_KEYS))
        )
    counterpart = key.get("counterpart")
    if counterpart is not None:
        counterpart = nonempty_text(counterpart, "%s.counterpart" % label, code=code)
    category = key.get("category")
    if category not in FACTOR_CATEGORIES:
        raise EngineError(
            code,
            "%s.category must be one of %s"
            % (label, ", ".join(FACTOR_CATEGORIES)),
        )
    return {"counterpart": counterpart, "category": category}


def validate_active_factors(factors, what, code="invalid_compartment"):
    """Shape-check the rolling factor queue (v1.83 form): entries are
    keyed by (counterpart, category), ordered by last_touched
    ascending (oldest first), at most ACTIVE_FACTOR_LIMIT of them."""
    rows = require_list(factors, "%s active_factors" % what, code=code)
    if len(rows) > ACTIVE_FACTOR_LIMIT:
        raise EngineError(
            code,
            "%s active_factors holds %s entries; the limit is %s"
            % (what, len(rows), ACTIVE_FACTOR_LIMIT),
        )
    cleaned = []
    seen_keys = []
    previous_touched = None
    for index, row in enumerate(rows):
        label = "%s active_factors[%s]" % (what, index)
        require_object(row, label, code=code)
        extra = [key for key in row if key not in ACTIVE_FACTOR_KEYS]
        missing = [key for key in ACTIVE_FACTOR_KEYS if key not in row]
        if missing or extra:
            raise EngineError(
                code, "%s keys must be %s" % (label, ", ".join(ACTIVE_FACTOR_KEYS))
            )
        key = validate_factor_key(row.get("key"), "%s.key" % label, code=code)
        marker = (key["counterpart"], key["category"])
        if marker in seen_keys:
            raise EngineError(code, "%s duplicates factor key %s" % (label, marker))
        seen_keys.append(marker)
        sources = require_list(
            row.get("source_records"), "%s.source_records" % label, code=code
        )
        touched = nonempty_text(
            row.get("last_touched"), "%s.last_touched" % label, code=code
        )
        if previous_touched is not None and touched < previous_touched:
            raise EngineError(
                code,
                "%s queue is not ordered by last_touched ascending" % label,
            )
        previous_touched = touched
        cleaned.append(
            {
                "id": nonempty_text(row.get("id"), "%s.id" % label, code=code),
                "key": key,
                "text": nonempty_text(row.get("text"), "%s.text" % label, code=code),
                "source_records": [
                    nonempty_text(item, "%s.source_records[]" % label, code=code)
                    for item in sources
                ],
                "last_touched": touched,
            }
        )
    return cleaned


def validate_longterm_memory(longterm, what, code="invalid_compartment"):
    require_object(longterm, "%s longterm_memory" % what, code=code)
    extra = [key for key in longterm if key not in ("people", "feeling")]
    if extra:
        raise EngineError(
            code, "%s longterm_memory keys must be people, feeling" % what
        )
    people = longterm.get("people") or {}
    require_object(people, "%s longterm_memory.people" % what, code=code)
    cleaned_people = {}
    for cid, snap in people.items():
        label = "%s longterm_memory.people.%s" % (what, cid)
        require_object(snap, label, code=code)
        snap_extra = [key for key in snap if key not in PEOPLE_SNAPSHOT_KEYS]
        snap_missing = [key for key in PEOPLE_SNAPSHOT_KEYS if key not in snap]
        if snap_missing or snap_extra:
            raise EngineError(
                code,
                "%s keys must be %s" % (label, ", ".join(PEOPLE_SNAPSHOT_KEYS)),
            )
        text = snap.get("text")
        if not isinstance(text, str) or not text.strip():
            raise EngineError(code, "%s.text is empty" % label)
        if len(text) > PEOPLE_SNAPSHOT_LIMIT:
            raise EngineError(
                code,
                "%s.text is %s chars; the snapshot limit is %s"
                % (label, len(text), PEOPLE_SNAPSHOT_LIMIT),
            )
        basis = require_list(snap.get("basis"), "%s.basis" % label, code=code)
        cleaned_people[cid] = {
            "text": text,
            "updated": nonempty_text(snap.get("updated"), "%s.updated" % label, code=code),
            "basis": [
                nonempty_text(item, "%s.basis[]" % label, code=code) for item in basis
            ],
        }
    feeling = longterm.get("feeling")
    cleaned_feeling = None
    if feeling is not None:
        require_object(feeling, "%s longterm_memory.feeling" % what, code=code)
        f_extra = [key for key in feeling if key not in FEELING_KEYS]
        f_missing = [key for key in FEELING_KEYS if key not in feeling]
        if f_missing or f_extra:
            raise EngineError(
                code,
                "%s longterm_memory.feeling keys must be %s"
                % (what, ", ".join(FEELING_KEYS)),
            )
        if not isinstance(feeling.get("text"), str):
            raise EngineError(code, "%s longterm_memory.feeling.text must be a string" % what)
        cleaned_feeling = {
            "text": feeling["text"],
            "updated": nonempty_text(
                feeling.get("updated"), "%s longterm_memory.feeling.updated" % what, code=code
            ),
        }
    return {"people": cleaned_people, "feeling": cleaned_feeling}


def validate_stored_cockpit(record, character_id, code="invalid_compartment"):
    """Shape-check a stored cockpit. Does not judge freshness."""
    what = "compartment %s" % character_id
    require_object(record, what, code=code)
    if record.get("character_id") != character_id:
        raise EngineError(code, "%s character_id must be %s" % (what, character_id))
    if is_layers_cockpit(record):
        allowed = {
            "character_id", "narrative_digest", "deliberation_lines",
            "clothing_layers",
        } | set(LAYER_KEYS)
        extra = [key for key in record if key not in allowed]
        missing = [key for key in LAYER_KEYS if key not in record]
        if missing or extra:
            raise EngineError(
                code,
                "%s layers cockpit keys must be character_id, %s"
                % (what, ", ".join(LAYER_KEYS)),
            )
        validate_active_factors(record.get("active_factors"), what, code)
        validate_longterm_memory(record.get("longterm_memory"), what, code)
        if "deliberation_lines" in record:
            _validate_lines(record.get("deliberation_lines"), what, code)
        if "narrative_digest" in record:
            nonempty_text(record["narrative_digest"], "%s narrative_digest" % what, code=code)
        if "clothing_layers" in record:
            from engine.clothing import validate_layers

            validate_layers(record["clothing_layers"], what=what + " clothing_layers", code=code)
        return True
    allowed = (
        set(COCKPIT_KEYS)
        | set(OPTIONAL_COCKPIT_KEYS)
        | set(LAYER_KEYS)
        | set(LEGACY_COCKPIT_KEYS)
        | {"clothing_layers"}
    )
    extra = [key for key in record if key not in allowed]
    missing = [key for key in COCKPIT_KEYS if key not in record]
    if missing or extra:
        raise EngineError(
            code,
            "%s keys must be %s" % (what, ", ".join(COCKPIT_KEYS)),
        )
    _validate_situation(record.get("current_situation"), what, code)
    _validate_lines(record.get("deliberation_lines"), what, code)
    if "models_of_others" in record:
        _validate_models(record.get("models_of_others"), what, code)
    if "update_log" in record:
        _validate_log(record.get("update_log"), what, code)
    _validate_action_claims(record.get("action_claims"), what, code)
    if "active_factors" in record:
        validate_active_factors(record.get("active_factors"), what, code)
    if "longterm_memory" in record:
        validate_longterm_memory(record.get("longterm_memory"), what, code)
    if "replans" in record:
        from engine.replan import validate_stored_replans

        validate_stored_replans(record["replans"], code)
    if "behavior_claims" in record:
        from engine.behaviors import validate_behavior_claims

        validate_behavior_claims(record["behavior_claims"], what, code)
    if "narrative_digest" in record:
        nonempty_text(record["narrative_digest"], "%s narrative_digest" % what, code=code)
    if "clothing_layers" in record:
        from engine.clothing import validate_layers

        validate_layers(record["clothing_layers"], what=what + " clothing_layers", code=code)
    return True


def plan_close_writeback(paths, closing, world, segment_id):
    """Build the cockpit files this close must commit.

    No cockpit files and no `compartment_writeback` key: old format,
    return `{}`. Any existing file must have a writeback entry or the
    close is `compartment_writeback_missing`. A writeback on an old
    dataset creates those files.
    """
    existing = [cid for cid, _path in iter_cockpit_files(paths)]
    present = isinstance(closing, dict) and "compartment_writeback" in closing
    writeback = closing.get("compartment_writeback") if present else None
    if not existing and not present:
        return {}, {}
    # Layers-only cockpits ride along: a close may update
    # their layers but is not required to name them.
    required_existing = []
    for cid, path in iter_cockpit_files(paths):
        try:
            stored = read_json(path)
        except EngineError:
            stored = None
        if stored is not None and is_layers_cockpit(stored):
            continue
        required_existing.append(cid)
    if not isinstance(writeback, dict):
        if present:
            raise EngineError(
                "invalid_compartment",
                "compartment_writeback must be an object",
            )
        if not required_existing:
            return {}, {}
        raise EngineError(
            "compartment_writeback_missing",
            "compartment writeback missing for %s" % ", ".join(required_existing),
        )
    missing = [cid for cid in required_existing if cid not in writeback]
    if missing:
        raise EngineError(
            "compartment_writeback_missing",
            "compartment writeback missing for %s" % ", ".join(missing),
        )
    built = {}
    log_entries = {}
    for cid in sorted(writeback):
        _require_character(paths, cid)
        previous = None
        path = paths.protagonist_compartment(cid)
        if path.is_file():
            previous = read_json(path)
            validate_stored_cockpit(previous, cid)
        if previous is not None and is_layers_cockpit(previous):
            if _route_writeback(previous, writeback[cid]):
                previous = _promote_layers_previous(previous)
                built[cid], entry = apply_writeback(
                    previous,
                    writeback[cid],
                    world,
                    cid,
                    trigger="segment_close",
                    segment_id=segment_id,
                    paths=paths,
                )
            else:
                built[cid], entry = apply_layers_writeback(
                    previous, writeback[cid], cid, closing=True, paths=paths
                )
        else:
            built[cid], entry = apply_writeback(
                previous,
                writeback[cid],
                world,
                cid,
                trigger="segment_close",
                segment_id=segment_id,
                paths=paths,
            )
        if entry is not None:
            log_entries[cid] = entry
        from engine.behaviors import assert_claims_backed

        assert_claims_backed(paths, built[cid])
        # v1.97: the protagonist cockpit carries the protagonist own full
        # clothing layers, stamped by the program from world state
        # (post-close), never executor-filled.
        _row = ((world or {}).get("characters") or {}).get(cid) or {}
        if isinstance(_row.get("clothing_layers"), dict):
            built[cid]["clothing_layers"] = copy.deepcopy(_row["clothing_layers"])
    return built, log_entries


def apply_touch(paths, payload, world):
    """Build the cockpit record for `compartment touch`. Does not write."""
    require_object(payload, "compartment touch", code="invalid_compartment")
    if "character_id" not in payload:
        raise EngineError("invalid_compartment", "compartment touch missing character_id")
    character_id = nonempty_text(
        payload.get("character_id"),
        "character_id",
        code="invalid_compartment",
    )
    trigger = payload.get("trigger")
    if trigger not in TOUCH_TRIGGERS:
        raise EngineError(
            "invalid_compartment",
            "compartment touch trigger must be %s" % " or ".join(TOUCH_TRIGGERS),
        )
    _require_character(paths, character_id)
    body = {key: payload[key] for key in payload if key not in ("character_id", "trigger")}
    previous = None
    path = paths.protagonist_compartment(character_id)
    if path.is_file():
        previous = read_json(path)
        validate_stored_cockpit(previous, character_id)
    if previous is not None and is_layers_cockpit(previous):
        if _route_writeback(previous, body):
            previous = _promote_layers_previous(previous)
            record, log_entry = apply_writeback(
                previous,
                body,
                world,
                character_id,
                trigger=trigger,
                segment_id=None,
                paths=paths,
            )
        else:
            record, log_entry = apply_layers_writeback(
                previous, body, character_id, closing=False, paths=paths
            )
    else:
        record, log_entry = apply_writeback(
            previous,
            body,
            world,
            character_id,
            trigger=trigger,
            segment_id=None,
            paths=paths,
        )
    from engine.behaviors import assert_claims_backed

    assert_claims_backed(paths, record)
    return record, log_entry


_FULL_PAYLOAD_KEYS = (
    "understanding",
    "calculation",
    "deliberation_lines",
    "action_claims",
    "models_of_others",
    "behavior_claims",
)


def _promote_layers_previous(previous):
    """Synthesise a full-shaped previous from a layers-only record.

    A full writeback (one carrying situation texts) promotes a
    layers-only cockpit: the layers carry over, the situation is
    bound fresh from the payload by apply_writeback.
    """
    promoted = {
        "character_id": previous.get("character_id"),
        "current_situation": {
            "as_of_world_version": 0,
            "fact_refs": [],
            "understanding": "",
            "calculation": "",
        },
        "deliberation_lines": [],
        "action_claims": [],
    }
    for key in ("longterm_memory", "active_factors", "narrative_digest", "deliberation_lines"):
        if key in previous:
            promoted[key] = copy.deepcopy(previous[key])
    return promoted


def _route_writeback(previous, payload):
    """True when a layers-stored cockpit takes the full route."""
    return previous is not None and is_layers_cockpit(previous) and any(
        key in payload for key in _FULL_PAYLOAD_KEYS
    )


def apply_layers_writeback(previous, payload, character_id, closing=False, paths=None):
    """Update a layers-only cockpit. Returns (record, log_entry|None).

    Accepted payload keys: feeling_snapshot, people_snapshot_updates,
    factor_update, narrative_digest, summary, time. (A raw
    active_factors replacement is no longer accepted: since v1.83 the
    queue rolls at segment close through factor_update.) The log row
    is produced only when summary+time are present. At a segment close
    (closing=True) a layer character's writeback must carry the
    factor_update cell and a fresh feeling_snapshot (hard gates)."""
    what = "compartment %s" % character_id
    require_object(payload, what, code="invalid_compartment")
    allowed = {
        "feeling_snapshot",
        "people_snapshot_updates",
        "factor_update",
        "narrative_digest",
        "summary",
        "time",
    }
    extra = [key for key in payload if key not in allowed]
    if extra:
        raise EngineError(
            "invalid_compartment",
            "%s layers writeback extra keys: %s" % (what, ", ".join(sorted(extra))),
        )
    if "active_factors" in payload:
        raise EngineError(
            "invalid_compartment",
            "%s layers writeback may not replace active_factors wholesale; "
            "the queue rolls through factor_update at segment close" % what,
        )
    gated = closing and character_id in config_mod.layer_characters(paths)
    if not closing and "factor_update" in payload:
        raise EngineError(
            "invalid_compartment",
            "%s factor_update is a segment-close cell" % what,
        )
    record = copy.deepcopy(previous)
    when = payload.get("time")
    longterm = copy.deepcopy(previous.get("longterm_memory") or {"people": {}, "feeling": None})
    people = dict(longterm.get("people") or {})
    if "people_snapshot_updates" in payload:
        people = _apply_people_updates(
            people, payload.get("people_snapshot_updates"), when, what,
            owner_id=character_id, paths=paths,
        )
    feeling = longterm.get("feeling")
    if gated:
        feeling = {
            "text": _close_feeling(feeling, payload, what),
            "updated": nonempty_text(when, "%s time" % what, code="invalid_compartment"),
        }
    elif "feeling_snapshot" in payload:
        feeling = {
            "text": nonempty_text(
                payload.get("feeling_snapshot"), "%s feeling_snapshot" % what,
                code="invalid_compartment",
            ),
            "updated": nonempty_text(when, "%s time" % what, code="invalid_compartment"),
        }
    longterm["people"] = people
    longterm["feeling"] = feeling
    record["longterm_memory"] = longterm
    if gated or "factor_update" in payload:
        factors, lines = _apply_factor_update(
            record.get("active_factors"),
            record.get("deliberation_lines"),
            payload,
            when,
            what,
            character_id,
            paths,
        )
        record["active_factors"] = validate_active_factors(
            factors, what, "invalid_compartment"
        )
        if lines or "deliberation_lines" in record:
            record["deliberation_lines"] = _validate_lines(
                lines, what, "invalid_compartment"
            )
    if "narrative_digest" in payload:
        record["narrative_digest"] = nonempty_text(
            payload.get("narrative_digest"), "%s narrative_digest" % what,
            code="invalid_compartment",
        )
    validate_stored_cockpit(record, character_id)
    log_entry = None
    if payload.get("summary") and payload.get("time"):
        log_entry = {
            "time": payload["time"],
            "trigger": "segment_close",
            "summary": payload["summary"],
        }
    return record, log_entry


def _require_own_records(paths, owner_id, record_ids, what, code):
    """Every cited id must be a record of the owner's own store."""
    if paths is None:
        return
    from engine.records import get_record

    for rid in record_ids:
        record = get_record(paths, rid)
        if record is None:
            raise EngineError(
                code, "%s cites unknown record %s" % (what, rid)
            )
        if record.get("character") != owner_id:
            raise EngineError(
                code,
                "%s cites %s, a record of %s" % (what, rid, record.get("character")),
            )


def _apply_people_updates(people, updates, when, what, owner_id=None, paths=None):
    """Apply people_snapshot_updates (v1.83 shape): each value is
    {text, basis} — the 300-char cap measures the text only, and the
    basis (the qualitative-change source records, normally 2–5) is a
    structural field that must be non-empty and cite the writer's own
    records, else snapshot_basis_missing."""
    require_object(updates, "%s people_snapshot_updates" % what, code="invalid_compartment")
    when_text = nonempty_text(when, "%s time" % what, code="invalid_compartment")
    merged = dict(people)
    for cid, value in updates.items():
        label = "%s people_snapshot_updates.%s" % (what, cid)
        if not isinstance(value, dict):
            raise EngineError(
                "snapshot_basis_missing",
                "%s must be {text, basis}; a bare text carries no basis" % label,
            )
        extra = [key for key in value if key not in ("text", "basis")]
        if extra:
            raise EngineError(
                "invalid_compartment",
                "%s keys must be text, basis" % label,
            )
        text = value.get("text")
        if not isinstance(text, str) or not text.strip():
            raise EngineError(
                "invalid_compartment",
                "%s.text is empty" % label,
            )
        if len(text) > PEOPLE_SNAPSHOT_LIMIT:
            raise EngineError(
                "invalid_compartment",
                "%s.text is %s chars; the snapshot limit is %s"
                % (label, len(text), PEOPLE_SNAPSHOT_LIMIT),
            )
        basis = value.get("basis")
        if not isinstance(basis, list) or not basis:
            raise EngineError(
                "snapshot_basis_missing",
                "%s.basis is missing or empty" % label,
            )
        basis = [
            nonempty_text(item, "%s.basis[]" % label, code="snapshot_basis_missing")
            for item in basis
        ]
        _require_own_records(paths, owner_id, basis, label, "snapshot_basis_missing")
        merged[cid] = {"text": text, "updated": when_text, "basis": basis}
    return merged


def _close_feeling(previous_feeling, payload, what):
    """The feeling snapshot hard gate (v1.83, segment close only): the
    payload must carry a fresh feeling_snapshot — missing, empty, or
    verbatim-identical to the stored one is feeling_snapshot_missing.
    The cap measures the text only."""
    if "feeling_snapshot" not in payload:
        raise EngineError(
            "feeling_snapshot_missing",
            "%s close writeback carries no feeling_snapshot" % what,
        )
    text = payload.get("feeling_snapshot")
    if not isinstance(text, str) or not text.strip():
        raise EngineError(
            "feeling_snapshot_missing",
            "%s feeling_snapshot is empty" % what,
        )
    if len(text) > FEELING_TEXT_LIMIT:
        raise EngineError(
            "invalid_compartment",
            "%s feeling_snapshot is %s chars; the limit is %s"
            % (what, len(text), FEELING_TEXT_LIMIT),
        )
    previous_text = None
    if isinstance(previous_feeling, dict):
        previous_text = previous_feeling.get("text")
    if previous_text is not None and text == previous_text:
        raise EngineError(
            "feeling_snapshot_missing",
            "%s feeling_snapshot is a verbatim carry-over of the stored one"
            % what,
        )
    return text


def _factor_id(key):
    counterpart = key.get("counterpart") or "SELF"
    return "AF-%s-%s" % (counterpart, key.get("category"))


def _rolloff_line(factor, when, existing_ids):
    line_id = "L-ROLLOFF-%s" % factor["id"]
    base = line_id
    n = 2
    while line_id in existing_ids:
        line_id = "%s-%s" % (base, n)
        n += 1
    return {
        "id": line_id,
        "topic": "factor rolloff handoff (unresolved)",
        "status": "open",
        "content": factor["text"],
        "updated_at": when,
        "evidence_refs": [],
        "source": "factor_rolloff",
    }


def _apply_factor_update(factors, lines, payload, when, what, owner_id, paths):
    """Apply the close's factor_update cell mechanically (v1.83).

    The cell is mandatory at a layer character's close
    (factor_update_missing). Matching is by key: a hit replaces the
    text, unions the source records, re-stamps last_touched and moves
    to the tail; a miss appends at the tail. The queue is then
    ordered by last_touched and evicted from the head past the cap;
    an evicted unresolved entry is first copied verbatim into
    deliberation_lines (source factor_rolloff). Returns
    (factors, lines)."""
    if "factor_update" not in payload:
        raise EngineError(
            "factor_update_missing",
            "%s close writeback carries no factor_update" % what,
        )
    update = payload.get("factor_update")
    require_object(update, "%s factor_update" % what, code="invalid_compartment")
    action = update.get("action")
    if action not in ("none", "add", "update"):
        raise EngineError(
            "invalid_compartment",
            "%s factor_update.action must be none, add or update" % what,
        )
    queue = copy.deepcopy(factors or [])
    lines = list(lines or [])
    if action == "none":
        extra = [key for key in update if key != "action"]
        if extra:
            raise EngineError(
                "invalid_compartment",
                "%s factor_update with action none carries extra keys: %s"
                % (what, ", ".join(sorted(extra))),
            )
        return queue, lines
    extra = [
        key for key in update if key not in ("action", "key", "text", "source_records")
    ]
    if extra:
        raise EngineError(
            "invalid_compartment",
            "%s factor_update extra keys: %s" % (what, ", ".join(sorted(extra))),
        )
    key = validate_factor_key(
        update.get("key"), "%s factor_update.key" % what, code="invalid_compartment"
    )
    text = update.get("text")
    if not isinstance(text, str) or not text.strip():
        raise EngineError(
            "invalid_compartment", "%s factor_update.text is empty" % what
        )
    if len(text) > FACTOR_TEXT_LIMIT:
        raise EngineError(
            "invalid_compartment",
            "%s factor_update.text is %s chars; the limit is %s"
            % (what, len(text), FACTOR_TEXT_LIMIT),
        )
    sources = require_list(
        update.get("source_records"),
        "%s factor_update.source_records" % what,
        code="invalid_compartment",
    )
    if not sources:
        raise EngineError(
            "invalid_compartment",
            "%s factor_update.source_records is empty" % what,
        )
    sources = [
        nonempty_text(item, "%s factor_update.source_records[]" % what,
                      code="invalid_compartment")
        for item in sources
    ]
    _require_own_records(paths, owner_id, sources, "%s factor_update" % what,
                         "invalid_compartment")
    when_text = nonempty_text(when, "%s time" % what, code="invalid_compartment")
    hit = None
    for index, row in enumerate(queue):
        row_key = row.get("key") or {}
        if (row_key.get("counterpart"), row_key.get("category")) == (
            key["counterpart"],
            key["category"],
        ):
            hit = index
            break
    if hit is not None:
        row = queue.pop(hit)
        merged_sources = list(row.get("source_records") or [])
        for rid in sources:
            if rid not in merged_sources:
                merged_sources.append(rid)
        row["text"] = text
        row["source_records"] = merged_sources
        row["last_touched"] = when_text
        queue.append(row)
    else:
        deduped = []
        for rid in sources:
            if rid not in deduped:
                deduped.append(rid)
        queue.append(
            {
                "id": _factor_id(key),
                "key": key,
                "text": text,
                "source_records": deduped,
                "last_touched": when_text,
            }
        )
    queue.sort(key=lambda row: row.get("last_touched") or "")
    while len(queue) > ACTIVE_FACTOR_LIMIT:
        evicted = queue.pop(0)
        if (evicted.get("key") or {}).get("category") == "unresolved":
            lines.append(
                _rolloff_line(evicted, when_text, [row["id"] for row in lines])
            )
    return queue, lines


def _people_from_models(models, when, base_people):
    """Convert legacy models_of_others entries into people snapshots.

    Returns (people, keep_legacy). An entry whose model text exceeds
    the snapshot cap is not truncated: the caller keeps the legacy
    list alongside so nothing is silently lost.
    """
    people = dict(base_people or {})
    keep_legacy = False
    for entry in models or []:
        text = entry.get("model") or ""
        if len(text) > PEOPLE_SNAPSHOT_LIMIT:
            keep_legacy = True
            continue
        people[entry["character_id"]] = {
            "text": text,
            "updated": when,
            "basis": [],
        }
    return people, keep_legacy


def apply_writeback(previous, payload, world, character_id, trigger, segment_id=None, paths=None):
    """Return (next cockpit record, log entry for the cold layer).

    v1.80: the stored record no longer carries `update_log` or
    `replans` — the caller appends the returned log entry to
    audit/update_log/<id>.jsonl and replan records live in
    audit/replans.json. Her models of others are stored as
    longterm_memory.people snapshots; a `models_of_others` payload is
    still accepted and converted.
    """
    what = "compartment %s" % character_id
    require_object(payload, what, code="invalid_compartment")
    if trigger not in LOG_TRIGGERS:
        raise EngineError(
            "invalid_compartment",
            "%s trigger must be %s" % (what, ", ".join(LOG_TRIGGERS)),
        )
    extra = [key for key in payload if key not in WRITEBACK_KEYS]
    if extra:
        raise EngineError(
            "invalid_compartment",
            "%s writeback extra keys: %s" % (what, ", ".join(sorted(extra))),
        )
    creating = previous is None
    required = _CLOSE_REQUIRED if trigger == "segment_close" else ()
    if creating:
        required = _CREATE_REQUIRED + ("summary", "time")
    missing = [key for key in required if key not in payload]
    if missing:
        raise EngineError(
            "invalid_compartment",
            "%s writeback missing: %s" % (what, ", ".join(missing)),
        )
    understanding = _taken_text(payload, previous, "understanding", what)
    calculation = _taken_text(payload, previous, "calculation", what)
    if "deliberation_lines" in payload or creating:
        lines = _validate_lines(payload.get("deliberation_lines"), what, "invalid_compartment")
    else:
        lines = copy.deepcopy(previous["deliberation_lines"])
    if "action_claims" in payload or creating:
        claims = _validate_action_claims(
            payload.get("action_claims", [] if creating else None),
            what,
            "invalid_compartment",
        )
    else:
        claims = copy.deepcopy(previous["action_claims"])
    if "behavior_claims" in payload:
        from engine.behaviors import validate_behavior_claims

        behavior_claims = validate_behavior_claims(
            payload.get("behavior_claims"), what, "invalid_compartment"
        )
    elif previous is not None and "behavior_claims" in previous:
        behavior_claims = copy.deepcopy(previous["behavior_claims"])
    else:
        behavior_claims = None
    if "narrative_digest" in payload:
        narrative_digest = nonempty_text(
            payload.get("narrative_digest"),
            "%s narrative_digest" % what,
            code="invalid_compartment",
        )
    elif previous is not None and "narrative_digest" in previous:
        narrative_digest = previous["narrative_digest"]
    else:
        narrative_digest = None
    summary = nonempty_text(payload.get("summary"), "%s summary" % what, code="invalid_compartment")
    when = nonempty_text(payload.get("time"), "%s time" % what, code="invalid_compartment")
    archive_ids = _archive_ids(payload, segment_id, what)
    situation = _bind_situation(
        world, character_id, understanding, calculation, archive_ids
    )

    # --- v1.80 layers -------------------------------------------------
    prev_longterm = (previous or {}).get("longterm_memory") or {}
    people = copy.deepcopy(prev_longterm.get("people") or {})
    legacy_models = None
    if previous is not None and "models_of_others" in previous and not prev_longterm:
        people, keep = _people_from_models(previous["models_of_others"], when, people)
        if keep:
            legacy_models = copy.deepcopy(previous["models_of_others"])
    if "models_of_others" in payload:
        models = _validate_models(payload.get("models_of_others"), what, "invalid_compartment")
        people, keep = _people_from_models(models, when, people)
        if keep:
            legacy_models = models
    if "people_snapshot_updates" in payload:
        people = _apply_people_updates(
            people, payload.get("people_snapshot_updates"), when, what,
            owner_id=character_id, paths=paths,
        )
    # v1.83 hard gates bind the layer characters at
    # segment close: a fresh feeling_snapshot and the factor_update
    # cell are mandatory, and the factor queue rolls mechanically.
    gated = trigger == "segment_close" and character_id in config_mod.layer_characters(paths)
    if "factor_update" in payload and trigger != "segment_close":
        raise EngineError(
            "invalid_compartment",
            "%s factor_update is a segment-close cell" % what,
        )
    feeling = copy.deepcopy(prev_longterm.get("feeling"))
    if gated:
        feeling = {"text": _close_feeling(feeling, payload, what), "updated": when}
    elif "feeling_snapshot" in payload:
        feeling = {
            "text": nonempty_text(
                payload.get("feeling_snapshot"), "%s feeling_snapshot" % what,
                code="invalid_compartment",
            ),
            "updated": when,
        }
    layers_touched = bool(
        prev_longterm
        or "models_of_others" in payload
        or "people_snapshot_updates" in payload
        or "feeling_snapshot" in payload
        or "factor_update" in payload
    )
    active_factors = None
    if previous is not None and "active_factors" in previous:
        active_factors = copy.deepcopy(previous["active_factors"])
    if gated:
        active_factors, lines = _apply_factor_update(
            active_factors, lines, payload, when, what, character_id, paths
        )
        active_factors = validate_active_factors(
            active_factors, what, "invalid_compartment"
        )

    record = {
        "character_id": character_id,
        "current_situation": situation,
        "deliberation_lines": lines,
        "action_claims": claims,
    }
    if active_factors is not None:
        record["active_factors"] = active_factors
    if layers_touched:
        record["longterm_memory"] = {"people": people, "feeling": feeling}
    if legacy_models is not None:
        record["models_of_others"] = legacy_models
    if behavior_claims is not None:
        record["behavior_claims"] = behavior_claims
    if narrative_digest is not None:
        record["narrative_digest"] = narrative_digest
    validate_stored_cockpit(record, character_id)
    log_entry = {"time": when, "trigger": trigger, "summary": summary}
    return record, log_entry


def cockpit_findings(paths, world):
    """Freshness and zombie findings. No cockpit files means no findings."""
    rows = iter_cockpit_files(paths)
    if not rows:
        return []
    world = world if isinstance(world, dict) else {}
    appointments = _appointment_index(paths)
    resolved_anomalies = _resolved_anomaly_ids(paths)
    open_unresolved = set(_unresolved_ids(world))
    findings = []
    for character_id, path in rows:
        try:
            record = read_json(path)
            validate_stored_cockpit(record, character_id)
        except EngineError as err:
            findings.append(
                {
                    "kind": err.code,
                    "character_id": character_id,
                    "path": paths.rel(path),
                    "detail": err.detail,
                }
            )
            continue
        if is_layers_cockpit(record):
            continue
        stale = _staleness_detail(record, world)
        if stale:
            findings.append(
                {
                    "kind": "compartment_stale",
                    "character_id": character_id,
                    "detail": "compartment %s is stale: %s" % (character_id, stale),
                }
            )
        for line in record["deliberation_lines"]:
            if line.get("status") != "open":
                continue
            for ref in line.get("evidence_refs") or []:
                if _ref_is_resolved(ref, appointments, open_unresolved, resolved_anomalies):
                    findings.append(
                        {
                            "kind": "deliberation_line_zombie",
                            "character_id": character_id,
                            "line_id": line.get("id"),
                            "ref": ref,
                            "detail": "deliberation line %s is open but cites resolved %s"
                            % (line.get("id"), ref),
                        }
                    )
                    break
    return findings


def _require_character(paths, character_id):
    try:
        path = paths.character(character_id)
    except EngineError:
        raise EngineError(
            "missing_character_file",
            "missing character file for %s" % character_id,
        )
    if not path.is_file():
        raise EngineError(
            "missing_character_file",
            "missing character file for %s" % character_id,
        )


def _taken_text(payload, previous, key, what):
    if key in payload:
        return nonempty_text(
            payload.get(key),
            "%s %s" % (what, key),
            code="invalid_compartment",
        )
    if previous is None:
        raise EngineError("invalid_compartment", "%s writeback missing: %s" % (what, key))
    return previous["current_situation"][key]


def _archive_ids(payload, segment_id, what):
    ids = []
    if isinstance(segment_id, str) and segment_id.strip():
        ids.append(segment_id.strip())
    if "archive_refs" not in payload:
        return ids
    raw = require_list(
        payload.get("archive_refs"),
        "%s archive_refs" % what,
        code="invalid_compartment",
    )
    for index, item in enumerate(raw):
        text = nonempty_text(
            item,
            "%s archive_refs[%s]" % (what, index),
            code="invalid_compartment",
        )
        if text not in ids:
            ids.append(text)
    return ids


def _bind_situation(world, character_id, understanding, calculation, archive_ids):
    version = world.get("version") if isinstance(world, dict) else None
    if type(version) is not int:
        raise EngineError(
            "invalid_compartment",
            "world.version must be an int to bind compartment %s" % character_id,
        )
    fact_refs = []
    characters = world.get("characters") if isinstance(world.get("characters"), dict) else {}
    state = characters.get(character_id) if isinstance(characters.get(character_id), dict) else {}
    for part in STATE_PARTS:
        text = state.get(part)
        if isinstance(text, str) and text.strip():
            fact_refs.append(
                {
                    "kind": "world_state",
                    "character_id": character_id,
                    "part": part,
                    "digest": sha256_text(text),
                }
            )
    for segment_id in archive_ids:
        fact_refs.append({"kind": "segment_archive", "segment_id": segment_id})
    return {
        "as_of_world_version": version,
        "fact_refs": fact_refs,
        "understanding": understanding,
        "calculation": calculation,
    }


def _validate_situation(situation, what, code):
    require_object(situation, "%s current_situation" % what, code=code)
    extra = [key for key in situation if key not in SITUATION_KEYS]
    missing = [key for key in SITUATION_KEYS if key not in situation]
    if missing or extra:
        raise EngineError(
            code,
            "%s current_situation keys must be %s" % (what, ", ".join(SITUATION_KEYS)),
        )
    version = situation.get("as_of_world_version")
    if type(version) is not int:
        raise EngineError(code, "%s as_of_world_version must be an int" % what)
    nonempty_text(situation.get("understanding"), "%s understanding" % what, code=code)
    nonempty_text(situation.get("calculation"), "%s calculation" % what, code=code)
    refs = require_list(situation.get("fact_refs"), "%s fact_refs" % what, code=code)
    for index, ref in enumerate(refs):
        _validate_fact_ref(ref, "%s fact_refs[%s]" % (what, index), code)
    return situation


def _validate_fact_ref(ref, what, code):
    require_object(ref, what, code=code)
    kind = ref.get("kind")
    if kind == "world_state":
        extra = [key for key in ref if key not in WORLD_FACT_KEYS]
        missing = [key for key in WORLD_FACT_KEYS if key not in ref]
        if missing or extra:
            raise EngineError(
                code,
                "%s world_state keys must be %s" % (what, ", ".join(WORLD_FACT_KEYS)),
            )
        nonempty_text(ref.get("character_id"), "%s character_id" % what, code=code)
        if ref.get("part") not in STATE_PARTS:
            raise EngineError(code, "%s part must be a world state part" % what)
        digest = ref.get("digest")
        if not isinstance(digest, str) or not _DIGEST.match(digest):
            raise EngineError(code, "%s digest must be a sha256 hex" % what)
        return
    if kind == "segment_archive":
        extra = [key for key in ref if key not in ARCHIVE_FACT_KEYS]
        missing = [key for key in ARCHIVE_FACT_KEYS if key not in ref]
        if missing or extra:
            raise EngineError(
                code,
                "%s segment_archive keys must be %s" % (what, ", ".join(ARCHIVE_FACT_KEYS)),
            )
        nonempty_text(ref.get("segment_id"), "%s segment_id" % what, code=code)
        return
    raise EngineError(code, "%s kind must be world_state or segment_archive" % what)


def _validate_lines(lines, what, code):
    rows = require_list(lines, "%s deliberation_lines" % what, code=code)
    seen = []
    cleaned = []
    for index, line in enumerate(rows):
        label = "%s deliberation_lines[%s]" % (what, index)
        require_object(line, label, code=code)
        # `source` is an optional provenance marker (v1.83: the engine
        # stamps factor_rolloff on lines it creates from evicted
        # unresolved factors); hand-written lines simply omit it.
        extra = [key for key in line if key not in LINE_KEYS and key != "source"]
        missing = [key for key in LINE_KEYS if key not in line]
        if missing or extra:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(LINE_KEYS)))
        line_id = nonempty_text(line.get("id"), "%s.id" % label, code=code)
        if line_id in seen:
            raise EngineError(code, "%s duplicate deliberation line %s" % (what, line_id))
        seen.append(line_id)
        if line.get("status") not in LINE_STATUSES:
            raise EngineError(
                code,
                "%s status must be %s" % (label, ", ".join(LINE_STATUSES)),
            )
        topic = nonempty_text(line.get("topic"), "%s.topic" % label, code=code)
        content = nonempty_text(line.get("content"), "%s.content" % label, code=code)
        updated = nonempty_text(line.get("updated_at"), "%s.updated_at" % label, code=code)
        refs = require_list(line.get("evidence_refs"), "%s.evidence_refs" % label, code=code)
        cleaned_refs = []
        for ref_index, ref in enumerate(refs):
            cleaned_refs.append(
                nonempty_text(
                    ref,
                    "%s.evidence_refs[%s]" % (label, ref_index),
                    code=code,
                )
            )
        cleaned_line = {
            "id": line_id,
            "topic": topic,
            "status": line["status"],
            "content": content,
            "updated_at": updated,
            "evidence_refs": cleaned_refs,
        }
        if "source" in line:
            cleaned_line["source"] = nonempty_text(
                line.get("source"), "%s.source" % label, code=code
            )
        cleaned.append(cleaned_line)
    return cleaned


def _validate_models(models, what, code):
    rows = require_list(models, "%s models_of_others" % what, code=code)
    seen = []
    cleaned = []
    for index, entry in enumerate(rows):
        label = "%s models_of_others[%s]" % (what, index)
        cleaned.append(_validate_model_entry(entry, label, code))
        cid = cleaned[-1]["character_id"]
        if cid in seen:
            raise EngineError(code, "%s duplicate model %s" % (what, cid))
        seen.append(cid)
    return cleaned


def _validate_model_entry(entry, what, code):
    require_object(entry, what, code=code)
    mixed = [key for key in entry if key in ARCHIVE_MIX_KEYS]
    if mixed or _value_mixes_archive(entry.get("model")) or _value_mixes_archive(entry.get("evidence")):
        raise EngineError(
            "compartment_model_mixed",
            "%s mixes the protagonist model with the other character's archive" % what,
        )
    extra = [key for key in entry if key not in MODEL_KEYS]
    missing = [key for key in MODEL_KEYS if key not in entry]
    if missing or extra:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(MODEL_KEYS)))
    character_id = nonempty_text(entry.get("character_id"), "%s.character_id" % what, code=code)
    model = entry.get("model")
    evidence = entry.get("evidence")
    source = entry.get("source")
    if not isinstance(model, str) or isinstance(evidence, dict) or isinstance(source, dict):
        if _value_mixes_archive(model) or _value_mixes_archive(evidence) or _value_mixes_archive(source):
            raise EngineError(
                "compartment_model_mixed",
                "%s mixes the protagonist model with the other character's archive" % what,
            )
        raise EngineError(code, "%s model, evidence, and source must be strings" % what)
    model = nonempty_text(model, "%s.model" % what, code=code)
    evidence = nonempty_text(evidence, "%s.evidence" % what, code=code)
    source = nonempty_text(source, "%s.source" % what, code=code)
    if _source_is_their_archive(source, character_id):
        raise EngineError(
            "compartment_model_mixed",
            "%s source points at %s's archive" % (what, character_id),
        )
    return {
        "character_id": character_id,
        "model": model,
        "evidence": evidence,
        "source": source,
    }


def _value_mixes_archive(value):
    if isinstance(value, dict):
        if any(key in ARCHIVE_MIX_KEYS for key in value):
            return True
        return any(_value_mixes_archive(item) for item in value.values())
    if isinstance(value, list):
        return any(_value_mixes_archive(item) for item in value)
    return False


def _source_is_their_archive(source, character_id):
    text = source.strip().replace("\\", "/")
    if text.startswith("characters/%s" % character_id):
        return True
    for head in ("profile", "psych_state", "relations", "memory", "params"):
        prefix = "%s:%s" % (character_id, head)
        if text == prefix or text.startswith(prefix + ":") or text.startswith(prefix + "."):
            return True
    return False


def _validate_log(log, what, code):
    rows = require_list(log, "%s update_log" % what, code=code)
    cleaned = []
    for index, entry in enumerate(rows):
        label = "%s update_log[%s]" % (what, index)
        require_object(entry, label, code=code)
        extra = [key for key in entry if key not in LOG_KEYS]
        missing = [key for key in LOG_KEYS if key not in entry]
        if missing or extra:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(LOG_KEYS)))
        if entry.get("trigger") not in LOG_TRIGGERS:
            raise EngineError(
                code,
                "%s trigger must be %s" % (label, ", ".join(LOG_TRIGGERS)),
            )
        cleaned.append(
            {
                "time": nonempty_text(entry.get("time"), "%s.time" % label, code=code),
                "trigger": entry["trigger"],
                "summary": nonempty_text(entry.get("summary"), "%s.summary" % label, code=code),
            }
        )
    return cleaned


def _validate_action_claims(claims, what, code):
    """V9 dock. Completion needs a cockpit settlement and, when the claim
    names counterparties, a settlement row for each of them.
    """
    if claims is None:
        raise EngineError(code, "%s action_claims must be a list" % what)
    rows = require_list(claims, "%s action_claims" % what, code=code)
    seen = []
    cleaned = []
    for index, claim in enumerate(rows):
        label = "%s action_claims[%s]" % (what, index)
        require_object(claim, label, code=code)
        extra = [key for key in claim if key not in ACTION_CLAIM_KEYS]
        missing = [key for key in ACTION_CLAIM_KEYS if key not in claim]
        if missing or extra:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(ACTION_CLAIM_KEYS)))
        claim_id = nonempty_text(claim.get("id"), "%s.id" % label, code=code)
        if claim_id in seen:
            raise EngineError(code, "%s duplicate action claim %s" % (what, claim_id))
        seen.append(claim_id)
        if claim.get("verb") not in ACTION_VERBS:
            raise EngineError(
                code,
                "%s verb must be %s" % (label, ", ".join(ACTION_VERBS)),
            )
        summary = nonempty_text(claim.get("summary"), "%s.summary" % label, code=code)
        counterparties = _id_list(claim.get("counterparties"), "%s.counterparties" % label, code)
        settlement = _validate_settlement(
            claim.get("compartment_settlement"),
            "%s.compartment_settlement" % label,
            code,
        )
        counter_rows = _validate_counterparty_rows(
            claim.get("counterparty_settlements"),
            "%s.counterparty_settlements" % label,
            code,
        )
        reported = claim.get("reported_complete")
        if type(reported) is not bool:
            raise EngineError(code, "%s.reported_complete must be a bool" % label)
        if reported:
            _require_completion(claim_id, counterparties, settlement, counter_rows)
        cleaned.append(
            {
                "id": claim_id,
                "verb": claim["verb"],
                "summary": summary,
                "counterparties": counterparties,
                "compartment_settlement": settlement,
                "counterparty_settlements": counter_rows,
                "reported_complete": reported,
            }
        )
    return cleaned


def _require_completion(claim_id, counterparties, settlement, counter_rows):
    if not _settlement_is_done(settlement):
        raise EngineError(
            "action_completion_unbacked",
            "action %s is reported complete without a compartment settlement" % claim_id,
        )
    done = {
        row["character_id"]
        for row in counter_rows
        if row.get("settled") is True and isinstance(row.get("ref"), str) and row["ref"].strip()
    }
    missing = [cid for cid in counterparties if cid not in done]
    if missing:
        raise EngineError(
            "action_completion_unbacked",
            "action %s is reported complete without counterparty settlement for %s"
            % (claim_id, ", ".join(missing)),
        )


def _settlement_is_done(settlement):
    return (
        isinstance(settlement, dict)
        and settlement.get("settled") is True
        and isinstance(settlement.get("ref"), str)
        and settlement["ref"].strip() != ""
    )


def _validate_settlement(value, what, code):
    if value is None:
        return None
    require_object(value, what, code=code)
    extra = [key for key in value if key not in SETTLEMENT_KEYS]
    missing = [key for key in SETTLEMENT_KEYS if key not in value]
    if missing or extra:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(SETTLEMENT_KEYS)))
    if type(value.get("settled")) is not bool:
        raise EngineError(code, "%s.settled must be a bool" % what)
    at = nonempty_text(value.get("at"), "%s.at" % what, code=code)
    ref = value.get("ref")
    if ref is not None:
        ref = nonempty_text(ref, "%s.ref" % what, code=code)
    return {"settled": value["settled"], "at": at, "ref": ref}


def _validate_counterparty_rows(value, what, code):
    rows = require_list(value, what, code=code)
    cleaned = []
    for index, row in enumerate(rows):
        label = "%s[%s]" % (what, index)
        require_object(row, label, code=code)
        extra = [key for key in row if key not in COUNTERPARTY_KEYS]
        missing = [key for key in COUNTERPARTY_KEYS if key not in row]
        if missing or extra:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(COUNTERPARTY_KEYS)))
        if type(row.get("settled")) is not bool:
            raise EngineError(code, "%s.settled must be a bool" % label)
        ref = row.get("ref")
        if ref is not None:
            ref = nonempty_text(ref, "%s.ref" % label, code=code)
        cleaned.append(
            {
                "character_id": nonempty_text(
                    row.get("character_id"), "%s.character_id" % label, code=code
                ),
                "settled": row["settled"],
                "ref": ref,
            }
        )
    return cleaned


def _id_list(value, what, code):
    rows = require_list(value, what, code=code)
    cleaned = []
    for index, item in enumerate(rows):
        cleaned.append(nonempty_text(item, "%s[%s]" % (what, index), code=code))
    return cleaned


def _staleness_detail(record, world):
    situation = record["current_situation"]
    as_of = situation["as_of_world_version"]
    version = world.get("version") if isinstance(world, dict) else None
    reasons = []
    if type(version) is not int or as_of != version:
        reasons.append("world version %s, cockpit as_of %s" % (version, as_of))
    characters = world.get("characters") if isinstance(world.get("characters"), dict) else {}
    for ref in situation.get("fact_refs") or []:
        if not isinstance(ref, dict) or ref.get("kind") != "world_state":
            continue
        state = characters.get(ref.get("character_id"))
        text = state.get(ref.get("part")) if isinstance(state, dict) else None
        digest = sha256_text(text) if isinstance(text, str) else None
        if digest != ref.get("digest"):
            reasons.append(
                "world_state:%s:%s" % (ref.get("character_id"), ref.get("part"))
            )
    if not reasons:
        return None
    return "; ".join(reasons)


def _ref_is_resolved(ref, appointments, open_unresolved, resolved_anomalies):
    kind, rest = _split_evidence(ref)
    if kind == "appointment":
        entry = appointments.get(rest)
        return _appointment_is_resolved(entry)
    if kind == "unresolved":
        return rest not in open_unresolved
    if kind == "anomaly":
        return rest in resolved_anomalies
    return False


def _split_evidence(ref):
    if not isinstance(ref, str) or ":" not in ref:
        return None, None
    kind, rest = ref.split(":", 1)
    kind = kind.strip()
    rest = rest.strip()
    if kind not in EVIDENCE_KINDS or not rest:
        return None, None
    return kind, rest


def _appointment_is_resolved(entry):
    if not isinstance(entry, dict):
        return False
    if entry_claims_fulfilled(entry):
        return True
    return entry.get("fulfilment_status") in RESOLVED_APPOINTMENT_STATUSES


def _appointment_index(paths):
    try:
        doc = read_json_optional(paths.appointments)
    except EngineError:
        return {}
    if not isinstance(doc, dict) or not isinstance(doc.get("appointments"), list):
        return {}
    index = {}
    for index_no, entry in enumerate(doc["appointments"]):
        if isinstance(entry, dict):
            index[appointment_ref_key(entry, index_no)] = entry
    return index


def _resolved_anomaly_ids(paths):
    found = set()
    for fact in _iter_facts(paths):
        fact_id = fact.get("id")
        if not isinstance(fact_id, str) or not fact_id.strip():
            continue
        status = fact.get("status")
        if fact.get("resolved") is True or status in ("resolved", "closed"):
            found.add(fact_id.strip())
    return found


def _iter_facts(paths):
    try:
        doc = read_json_optional(paths.settlement_facts)
    except EngineError:
        doc = None
    if isinstance(doc, dict) and isinstance(doc.get("facts"), list):
        for fact in doc["facts"]:
            if isinstance(fact, dict):
                yield fact
    if not paths.archive.is_dir():
        return
    for path in sorted(paths.archive.glob("segment_*.json")):
        if not path.is_file():
            continue
        try:
            arch = read_json_optional(path)
        except EngineError:
            continue
        if not isinstance(arch, dict):
            continue
        for fact in arch.get("facts") or []:
            if isinstance(fact, dict):
                yield fact


def _unresolved_ids(world):
    items = world.get("unresolved") if isinstance(world, dict) else None
    if not isinstance(items, list):
        return []
    found = []
    for item in items:
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            if "id" in item:
                found.append(str(item["id"]))
            elif "text" in item:
                found.append(str(item["text"]))
    return found
