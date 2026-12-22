"""Behavior ledger. The world timeline moves when a behavior is determined.

Narrative text does not move a status. The only transitions are structured
settlement calls and, for fact-on-due behaviors, the clock. This module
does not read or write perturbations.json. Replan keeps its own record
shape; a yield is already on day.json before replan reads the axis.
"""

from __future__ import annotations

import copy

from engine.errors import EngineError
from engine.replan import (
    _hardened_detail,
    _overlaps,
    _point,
    _require_release,
    end_from_duration,
    interval_of,
)
from engine.schema import (
    NODE_CLASSES,
    canonical_json,
    nonempty_text,
    require_list,
    require_object,
)
from engine.store import read_json, read_json_optional, sha256_text


OWNED_BY = "engine"
DOC_KEYS = ("version", "owned_by", "behaviors")
SOURCES = ("self_decision", "command", "other_derivation", "bilateral")
TIME_FORMS = ("instant", "continuous", "open", "periodic")
VERIFICATIONS = ("fact_on_due", "pending_verify")
ACTIVE = ("determined", "in_progress")
TERMINAL = (
    "completed",
    "interrupted",
    "cancelled",
    "void_condition",
    "no_show",
)
STATUSES = ACTIVE + TERMINAL
ADD_KEYS = (
    "id",
    "actor",
    "content",
    "source",
    "determined_at",
    "time_form",
    "time_params",
    "status",
    "occupancy",
    "visibility",
    "completion_condition",
    "verification",
    "shared_scene",
)
STORED_KEYS = ADD_KEYS + ("yield_trace", "settlement", "fact")
OPTIONAL_ADD = ("release_evidence",)
OCCUPANCY_KEYS = ("place", "item", "channel")
SETTLEMENT_KEYS = ("event", "at", "by")
SETTLEMENT_EVENTS = (
    "clock",
    "complete",
    "interrupt",
    "cancel",
    "void_condition",
    "no_show",
    "verify_pass",
)
FACT_KEYS = (
    "id",
    "type",
    "behavior_id",
    "actor",
    "at",
    "text",
    "visibility",
    "distributed_to",
)
FACT_TYPES = ("behavior_no_show", "behavior_void_condition")
YIELD_KEYS = ("node_id", "node_class", "from", "to")
WINDOW_KEYS = ("start", "end")
CLAIM_KEYS = ("id", "actor", "behavior_id", "claimed_status")
SETTLE_INPUT = ("id", "event", "at", "by")
SETTLE_STATUS = {
    "complete": "completed",
    "interrupt": "interrupted",
    "cancel": "cancelled",
    "void-condition": "void_condition",
    "no-show": "no_show",
    "verify-pass": "completed",
}
IMMOVABLE = ("hard", "user")
VISIBLE_KEYS = (
    "id",
    "actor",
    "content",
    "status",
    "time_form",
    "time_params",
    "verification",
    "shared_scene",
    "completion_condition",
    "settlement",
    "fact",
)


def empty_document():
    return {"version": 0, "owned_by": OWNED_BY, "behaviors": []}


def load_document(paths):
    """Return the ledger, or None when the file is absent.

    Absence is the old-dataset exemption. A present file is validated.
    """
    path = paths.behaviors
    if not path.is_file():
        return None
    doc = read_json(path)
    validate_document(doc)
    return doc


def validate_document(doc, code="invalid_behavior"):
    require_object(doc, "behaviors.json", code=code)
    extra = [key for key in doc if key not in DOC_KEYS]
    missing = [key for key in DOC_KEYS if key not in doc]
    if extra or missing:
        raise EngineError(code, "behaviors.json keys must be %s" % ", ".join(DOC_KEYS))
    if doc.get("owned_by") != OWNED_BY:
        raise EngineError(code, "behaviors.json must be engine-owned")
    version = doc.get("version")
    if type(version) is not int or version < 0:
        raise EngineError(code, "behaviors.json version must be an int >= 0")
    rows = require_list(doc.get("behaviors"), "behaviors.json behaviors", code=code)
    seen = []
    for index, row in enumerate(rows):
        _validate_stored(row, "behaviors[%s]" % index, code)
        if row["id"] in seen:
            raise EngineError(code, "duplicate behavior id %s" % row["id"])
        seen.append(row["id"])
    return True


def constraint_rows(doc, segment):
    """In-progress behaviors and determined behaviors that have not ended.

    Completed, cancelled, interrupted, void, and no-show rows are not
    constraints. The row is the stored record plus overlaps_segment,
    which is null when the windows cannot be compared.
    """
    if not isinstance(doc, dict):
        return []
    seg_span = None
    if isinstance(segment, dict):
        seg_span = _closed_span(segment.get("start"), segment.get("end"))
    rows = []
    for behavior in doc.get("behaviors") or []:
        if not isinstance(behavior, dict) or behavior.get("status") not in ACTIVE:
            continue
        row = copy.deepcopy(behavior)
        span = _behavior_span(behavior)
        if seg_span is None or span is None:
            row["overlaps_segment"] = None
        else:
            row["overlaps_segment"] = _spans_overlap(span, seg_span)
        rows.append(row)
    return rows


def constraint_checksum(paths, segment):
    """`(checksum or None, rows)`. None means the ledger file is absent."""
    doc = load_document(paths)
    if doc is None:
        return None, []
    rows = constraint_rows(doc, segment)
    return sha256_text(canonical_json(rows)), rows


def visible_behaviors(doc, character_id):
    """Status rows the protagonist is allowed to see. Visibility is the field."""
    rows = []
    if not isinstance(doc, dict):
        return rows
    for behavior in doc.get("behaviors") or []:
        if not isinstance(behavior, dict):
            continue
        if character_id not in (behavior.get("visibility") or []):
            continue
        rows.append({key: copy.deepcopy(behavior.get(key)) for key in VISIBLE_KEYS})
    return rows


def list_payload(paths):
    doc = load_document(paths)
    if doc is None:
        return {"version": 0, "present": False, "behaviors": []}
    return {
        "version": doc["version"],
        "present": True,
        "behaviors": doc["behaviors"],
    }


def due_payload(paths, world_time):
    doc = load_document(paths)
    due = []
    if doc is None:
        return {"due": due}
    for behavior in doc["behaviors"]:
        if behavior["status"] not in ACTIVE:
            continue
        if not _is_due(behavior, world_time):
            continue
        due.append(
            {
                "id": behavior["id"],
                "actor": behavior["actor"],
                "status": behavior["status"],
                "verification": behavior["verification"],
                "content": behavior["content"],
                "shared_scene": behavior["shared_scene"],
            }
        )
    return {"due": due}


def plan_add(paths, payload):
    """Validate one determined behavior. Return `(doc, day or None)`.

    `day` is the yielded axis when a flexible or released framework node
    moved. Nothing is written. A conflict raises and the caller writes
    nothing.
    """
    code = "invalid_behavior"
    require_object(payload, "behavior", code=code)
    allowed = set(ADD_KEYS) | set(OPTIONAL_ADD)
    extra = [key for key in payload if key not in allowed]
    missing = [key for key in ADD_KEYS if key not in payload]
    if extra or missing:
        raise EngineError(code, "behavior keys must be %s" % ", ".join(ADD_KEYS))
    behavior = _clean_add(payload, code)
    evidence = payload.get("release_evidence")
    if evidence is not None and not isinstance(evidence, list):
        raise EngineError(code, "release_evidence must be a list")

    _require_character(paths, behavior["actor"])
    for cid in behavior["visibility"]:
        _require_character(paths, cid)
    _reject_foreign_command(paths, behavior)

    doc = load_document(paths)
    if doc is None:
        doc = empty_document()
    else:
        doc = copy.deepcopy(doc)
    if any(row["id"] == behavior["id"] for row in doc["behaviors"]):
        raise EngineError(code, "duplicate behavior id %s" % behavior["id"])

    _reject_occupancy(behavior, doc["behaviors"])
    _reject_clone(behavior, doc["behaviors"])
    day = read_json(paths.day)
    require_object(day, "day.json", code=code)
    new_day, traces = _yield_axis(paths, day, behavior, evidence)
    behavior["yield_trace"] = traces
    doc["behaviors"].append(behavior)
    doc["version"] = int(doc["version"]) + 1
    validate_document(doc)
    return doc, new_day


def plan_settle(paths, payload, world_time, segment_id):
    """Apply one settlement event. Return the files to commit.

    Clock expiry is not an event here. It runs at open and close.
    No-show and void-condition build a fact and name who receives it.
    """
    code = "invalid_behavior"
    require_object(payload, "settlement", code=code)
    extra = [key for key in payload if key not in SETTLE_INPUT]
    missing = [key for key in SETTLE_INPUT if key not in payload]
    if extra or missing:
        raise EngineError(code, "settlement keys must be %s" % ", ".join(SETTLE_INPUT))
    behavior_id = nonempty_text(payload.get("id"), "id", code=code)
    event = payload.get("event")
    if event not in SETTLE_STATUS:
        raise EngineError(
            code,
            "event must be %s" % ", ".join(SETTLE_STATUS),
        )
    at = nonempty_text(payload.get("at"), "at", code=code)
    by = nonempty_text(payload.get("by"), "by", code=code)
    if by not in ("actor", "counterparty", "engine"):
        _require_character(paths, by)

    doc = load_document(paths)
    if doc is None:
        raise EngineError("missing_file", "behaviors.json is absent")
    doc = copy.deepcopy(doc)
    behavior = _find(doc, behavior_id)
    _apply_event(behavior, event, at, by, world_time)

    fact = None
    appends = {}
    if event in ("no-show", "void-condition"):
        fact, appends = _build_fact(paths, behavior, event, at)
        behavior["fact"] = fact
    doc["version"] = int(doc["version"]) + 1
    validate_document(doc)
    ledger = {}
    if segment_id and appends:
        for cid in appends:
            path = paths.compartment(segment_id, cid)
            if path.is_file():
                ledger[cid] = appends[cid]
    return {
        "doc": doc,
        "memory": appends,
        "ledger": ledger,
        "segment_id": segment_id,
        "result": {
            "id": behavior["id"],
            "status": behavior["status"],
            "event": behavior["settlement"]["event"],
            "version": doc["version"],
            "fact": fact,
            "distributed_to": list(fact["distributed_to"]) if fact else [],
        },
    }


def prepare_clock(paths, world_time):
    """Settle due fact-on-due behaviors. Return `(doc or None, completed)`.

    Pending-verify behaviors stay where they are. The caller writes the
    document only when `completed` is non-empty, and writes nothing if
    this raises.
    """
    doc = load_document(paths)
    if doc is None:
        return None, []
    doc = copy.deepcopy(doc)
    completed = []
    for behavior in doc["behaviors"]:
        if behavior["status"] not in ACTIVE:
            continue
        if behavior["verification"] != "fact_on_due":
            continue
        if not _is_due(behavior, world_time):
            continue
        behavior["status"] = "completed"
        behavior["settlement"] = {
            "event": "clock",
            "at": world_time if isinstance(world_time, str) and world_time.strip() else _end_string(behavior),
            "by": "engine",
        }
        completed.append(
            {
                "id": behavior["id"],
                "status": behavior["status"],
                "settlement": copy.deepcopy(behavior["settlement"]),
            }
        )
    if completed:
        doc["version"] = int(doc["version"]) + 1
        validate_document(doc)
    return doc, completed


def assert_handover_clear(doc):
    """Close fails while a shared-scene behavior is still in progress."""
    if not isinstance(doc, dict):
        return
    stuck = [
        row["id"]
        for row in doc.get("behaviors") or []
        if isinstance(row, dict)
        and row.get("shared_scene") is True
        and row.get("status") == "in_progress"
    ]
    if stuck:
        raise EngineError(
            "handover_unsettled",
            "shared-scene behavior still in progress: %s" % ", ".join(stuck),
        )


def behavior_findings(paths):
    """Ledger shape, plus completion claims that the ledger does not back.

    A missing ledger file is not a finding. A cockpit with no
    `behavior_claims` key is old format and is not scanned.
    """
    findings = []
    doc = None
    path = paths.behaviors
    if path.is_file():
        try:
            doc = load_document(paths)
        except EngineError as err:
            findings.append(
                {
                    "kind": err.code,
                    "path": "behaviors.json",
                    "detail": err.detail,
                }
            )
    findings.extend(_claim_findings(paths, doc))
    return findings


def assert_claims_backed(paths, record):
    """Reject a write that reports someone else's behavior complete."""
    if not isinstance(record, dict) or "behavior_claims" not in record:
        return
    doc = None
    try:
        doc = load_document(paths)
    except EngineError:
        doc = None
    claimer = record.get("character_id")
    for claim in record.get("behavior_claims") or []:
        finding = _claim_finding(claimer, claim, doc)
        if finding:
            raise EngineError(finding["kind"], finding["detail"])


def validate_behavior_claims(claims, what, code):
    if claims is None:
        raise EngineError(code, "%s behavior_claims must be a list" % what)
    rows = require_list(claims, "%s behavior_claims" % what, code=code)
    seen = []
    cleaned = []
    for index, claim in enumerate(rows):
        label = "%s behavior_claims[%s]" % (what, index)
        require_object(claim, label, code=code)
        extra = [key for key in claim if key not in CLAIM_KEYS]
        missing = [key for key in CLAIM_KEYS if key not in claim]
        if extra or missing:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(CLAIM_KEYS)))
        claim_id = nonempty_text(claim.get("id"), "%s.id" % label, code=code)
        if claim_id in seen:
            raise EngineError(code, "%s duplicate behavior claim %s" % (what, claim_id))
        seen.append(claim_id)
        if claim.get("claimed_status") not in STATUSES:
            raise EngineError(
                code,
                "%s.claimed_status must be %s" % (label, ", ".join(STATUSES)),
            )
        cleaned.append(
            {
                "id": claim_id,
                "actor": nonempty_text(claim.get("actor"), "%s.actor" % label, code=code),
                "behavior_id": nonempty_text(
                    claim.get("behavior_id"), "%s.behavior_id" % label, code=code
                ),
                "claimed_status": claim["claimed_status"],
            }
        )
    return cleaned


def completion_verified(behavior):
    """True when a completion claim is backed by a settlement event.

    Fact-on-due is backed by the clock or by the actor's complete call.
    Pending-verify is backed only by verify-pass. A narrative claim is
    not a settlement.
    """
    if not isinstance(behavior, dict) or behavior.get("status") != "completed":
        return False
    settlement = behavior.get("settlement")
    if not isinstance(settlement, dict):
        return False
    event = settlement.get("event")
    if behavior.get("verification") == "pending_verify":
        return event == "verify_pass"
    if behavior.get("verification") == "fact_on_due":
        return event in ("clock", "complete")
    return False


def _claim_findings(paths, doc):
    from engine.cockpit import iter_cockpit_files

    findings = []
    index = _index(doc)
    for cid, path in iter_cockpit_files(paths):
        try:
            record = read_json(path)
        except EngineError:
            continue
        if not isinstance(record, dict) or "behavior_claims" not in record:
            continue
        claimer = record.get("character_id") if isinstance(record.get("character_id"), str) else cid
        claims = record.get("behavior_claims")
        if not isinstance(claims, list):
            continue
        for claim in claims:
            finding = _claim_finding(claimer, claim, index=index)
            if finding:
                findings.append(finding)
    return findings


def _claim_finding(claimer, claim, doc=None, index=None):
    if not isinstance(claim, dict):
        return None
    if claim.get("claimed_status") != "completed":
        return None
    actor = claim.get("actor")
    if not isinstance(actor, str) or not actor.strip():
        return None
    if actor == claimer:
        return None
    if index is None:
        index = _index(doc)
    behavior_id = claim.get("behavior_id")
    behavior = index.get(behavior_id) if isinstance(behavior_id, str) else None
    if behavior is not None and behavior.get("actor") == actor and completion_verified(behavior):
        return None
    claim_id = claim.get("id") if isinstance(claim.get("id"), str) else ""
    detail = "claim %s says %s completed behavior %s without a verified ledger record" % (
        claim_id,
        actor,
        behavior_id,
    )
    return {
        "kind": "behavior_unverified_claim",
        "character_id": claimer,
        "claim_id": claim_id,
        "actor": actor,
        "behavior_id": behavior_id,
        "detail": detail,
    }


def _index(doc):
    found = {}
    if not isinstance(doc, dict):
        return found
    for row in doc.get("behaviors") or []:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            found[row["id"]] = row
    return found


def _apply_event(behavior, event, at, by, world_time):
    if behavior["status"] not in ACTIVE:
        raise EngineError(
            "behavior_not_open",
            "behavior %s is %s" % (behavior["id"], behavior["status"]),
        )
    if event == "verify-pass" and behavior["verification"] != "pending_verify":
        raise EngineError(
            "behavior_verification_mismatch",
            "behavior %s is fact_on_due and does not take verify-pass" % behavior["id"],
        )
    if event == "complete" and behavior["verification"] == "pending_verify":
        raise EngineError(
            "behavior_verification_mismatch",
            "behavior %s completes only by verify-pass" % behavior["id"],
        )
    if event in ("no-show", "verify-pass") and not _is_due(behavior, world_time):
        raise EngineError(
            "behavior_not_due",
            "behavior %s is not due" % behavior["id"],
        )
    stored_event = {
        "complete": "complete",
        "interrupt": "interrupt",
        "cancel": "cancel",
        "void-condition": "void_condition",
        "no-show": "no_show",
        "verify-pass": "verify_pass",
    }[event]
    behavior["status"] = SETTLE_STATUS[event]
    behavior["settlement"] = {"event": stored_event, "at": at, "by": by}


def _build_fact(paths, behavior, event, at):
    kind = "behavior_no_show" if event == "no-show" else "behavior_void_condition"
    text = "behavior %s %s: %s" % (behavior["id"], event, behavior["content"])
    distributed = []
    appends = {}
    entry = {
        "time": at,
        "text": text,
        "source": "behavior:%s" % behavior["id"],
    }
    ledger_entry = {
        "source": "behavior:%s" % behavior["id"],
        "text": text,
        "time": at,
        "kind": kind,
    }
    for cid in behavior["visibility"]:
        _require_character(paths, cid)
        distributed.append(cid)
        appends[cid] = {
            "memory": copy.deepcopy(entry),
            "ledger": copy.deepcopy(ledger_entry),
        }
    fact = {
        "id": "%s:%s" % (behavior["id"], "no_show" if event == "no-show" else "void_condition"),
        "type": kind,
        "behavior_id": behavior["id"],
        "actor": behavior["actor"],
        "at": at,
        "text": text,
        "visibility": list(behavior["visibility"]),
        "distributed_to": distributed,
    }
    return fact, appends


def _clean_add(payload, code):
    behavior_id = _check_id(payload.get("id"), "behavior", code)
    actor = nonempty_text(payload.get("actor"), "actor", code=code)
    content = nonempty_text(payload.get("content"), "content", code=code)
    source = payload.get("source")
    if source not in SOURCES:
        raise EngineError(code, "source must be %s" % ", ".join(SOURCES))
    determined_at = nonempty_text(payload.get("determined_at"), "determined_at", code=code)
    time_form = payload.get("time_form")
    if time_form not in TIME_FORMS:
        raise EngineError(code, "time_form must be %s" % ", ".join(TIME_FORMS))
    time_params = _clean_time_params(payload.get("time_params"), time_form, code)
    status = payload.get("status")
    if status not in ACTIVE:
        raise EngineError(code, "status at add must be %s" % ", ".join(ACTIVE))
    occupancy = _clean_occupancy(payload.get("occupancy"), code)
    visibility = _clean_ids(payload.get("visibility"), "visibility", code)
    completion = nonempty_text(
        payload.get("completion_condition"), "completion_condition", code=code
    )
    verification = payload.get("verification")
    if verification not in VERIFICATIONS:
        raise EngineError(code, "verification must be %s" % ", ".join(VERIFICATIONS))
    shared = payload.get("shared_scene")
    if type(shared) is not bool:
        raise EngineError(code, "shared_scene must be a boolean")
    return {
        "id": behavior_id,
        "actor": actor,
        "content": content,
        "source": source,
        "determined_at": determined_at,
        "time_form": time_form,
        "time_params": time_params,
        "status": status,
        "occupancy": occupancy,
        "visibility": visibility,
        "completion_condition": completion,
        "verification": verification,
        "shared_scene": shared,
        "yield_trace": [],
        "settlement": None,
        "fact": None,
    }


def _clean_time_params(value, time_form, code):
    require_object(value, "time_params", code=code)
    if time_form == "instant":
        _exact_keys(value, ("at",), "time_params", code)
        return {"at": nonempty_text(value.get("at"), "time_params.at", code=code)}
    if time_form == "open":
        _exact_keys(value, ("start", "until"), "time_params", code)
        start = nonempty_text(value.get("start"), "time_params.start", code=code)
        until = nonempty_text(value.get("until"), "time_params.until", code=code)
        return {"start": start, "until": until}
    if time_form == "continuous":
        keys = ("start", "end")
    else:
        keys = ("start", "end", "every")
    _exact_keys(value, keys, "time_params", code)
    start = nonempty_text(value.get("start"), "time_params.start", code=code)
    end = nonempty_text(value.get("end"), "time_params.end", code=code)
    if interval_of(start, end) is None:
        raise EngineError(code, "time_params window cannot be computed")
    cleaned = {"start": start, "end": end}
    if time_form == "periodic":
        cleaned["every"] = nonempty_text(value.get("every"), "time_params.every", code=code)
    return cleaned


def _clean_occupancy(value, code):
    require_object(value, "occupancy", code=code)
    _exact_keys(value, OCCUPANCY_KEYS, "occupancy", code)
    cleaned = {}
    for key in OCCUPANCY_KEYS:
        item = value.get(key)
        if item is None:
            cleaned[key] = None
            continue
        if not isinstance(item, str) or not item.strip():
            raise EngineError(code, "occupancy.%s must be a non-empty string or null" % key)
        cleaned[key] = item
    return cleaned


def _clean_ids(value, what, code):
    rows = require_list(value, what, code=code)
    cleaned = []
    for index, item in enumerate(rows):
        text = nonempty_text(item, "%s[%s]" % (what, index), code=code)
        if text in cleaned:
            raise EngineError(code, "duplicate %s %s" % (what, text))
        cleaned.append(text)
    return cleaned


def _exact_keys(value, keys, what, code):
    extra = [key for key in value if key not in keys]
    missing = [key for key in keys if key not in value]
    if extra or missing:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(keys)))


def _validate_stored(row, what, code):
    require_object(row, what, code=code)
    extra = [key for key in row if key not in STORED_KEYS]
    missing = [key for key in STORED_KEYS if key not in row]
    if extra or missing:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(STORED_KEYS)))
    _check_id(row.get("id"), "behavior", code)
    nonempty_text(row.get("actor"), "%s.actor" % what, code=code)
    nonempty_text(row.get("content"), "%s.content" % what, code=code)
    if row.get("source") not in SOURCES:
        raise EngineError(code, "%s.source is not a determination source" % what)
    nonempty_text(row.get("determined_at"), "%s.determined_at" % what, code=code)
    if row.get("time_form") not in TIME_FORMS:
        raise EngineError(code, "%s.time_form is not a time form" % what)
    require_object(row.get("time_params"), "%s.time_params" % what, code=code)
    if row.get("status") not in STATUSES:
        raise EngineError(code, "%s.status is not a behavior status" % what)
    _clean_occupancy(row.get("occupancy"), code)
    _clean_ids(row.get("visibility"), "%s.visibility" % what, code)
    nonempty_text(row.get("completion_condition"), "%s.completion_condition" % what, code=code)
    if row.get("verification") not in VERIFICATIONS:
        raise EngineError(code, "%s.verification is not a verification" % what)
    if type(row.get("shared_scene")) is not bool:
        raise EngineError(code, "%s.shared_scene must be a boolean" % what)
    _validate_yield_trace(row.get("yield_trace"), what, code)
    _validate_settlement(row.get("settlement"), what, code)
    _validate_fact(row.get("fact"), what, code)


def _validate_yield_trace(value, what, code):
    rows = require_list(value, "%s.yield_trace" % what, code=code)
    for index, row in enumerate(rows):
        label = "%s.yield_trace[%s]" % (what, index)
        require_object(row, label, code=code)
        allowed = set(YIELD_KEYS)
        if "release_evidence" in row:
            allowed.add("release_evidence")
        extra = [key for key in row if key not in allowed]
        missing = [key for key in YIELD_KEYS if key not in row]
        if extra or missing:
            raise EngineError(code, "%s keys must be %s" % (label, ", ".join(YIELD_KEYS)))
        nonempty_text(row.get("node_id"), "%s.node_id" % label, code=code)
        if row.get("node_class") not in ("framework", "flexible"):
            raise EngineError(code, "%s.node_class is not a yielded class" % label)
        _validate_window(row.get("from"), "%s.from" % label, code)
        _validate_window(row.get("to"), "%s.to" % label, code)
        if "release_evidence" in row and not isinstance(row.get("release_evidence"), list):
            raise EngineError(code, "%s.release_evidence must be a list" % label)


def _validate_window(value, what, code):
    require_object(value, what, code=code)
    _exact_keys(value, WINDOW_KEYS, what, code)
    nonempty_text(value.get("start"), "%s.start" % what, code=code)
    nonempty_text(value.get("end"), "%s.end" % what, code=code)


def _validate_settlement(value, what, code):
    if value is None:
        return
    require_object(value, "%s.settlement" % what, code=code)
    _exact_keys(value, SETTLEMENT_KEYS, "%s.settlement" % what, code)
    if value.get("event") not in SETTLEMENT_EVENTS:
        raise EngineError(code, "%s.settlement.event is not a settlement event" % what)
    nonempty_text(value.get("at"), "%s.settlement.at" % what, code=code)
    nonempty_text(value.get("by"), "%s.settlement.by" % what, code=code)


def _validate_fact(value, what, code):
    if value is None:
        return
    require_object(value, "%s.fact" % what, code=code)
    _exact_keys(value, FACT_KEYS, "%s.fact" % what, code)
    nonempty_text(value.get("id"), "%s.fact.id" % what, code=code)
    if value.get("type") not in FACT_TYPES:
        raise EngineError(code, "%s.fact.type is not a behavior fact" % what)
    nonempty_text(value.get("behavior_id"), "%s.fact.behavior_id" % what, code=code)
    nonempty_text(value.get("actor"), "%s.fact.actor" % what, code=code)
    nonempty_text(value.get("at"), "%s.fact.at" % what, code=code)
    nonempty_text(value.get("text"), "%s.fact.text" % what, code=code)
    _clean_ids(value.get("visibility"), "%s.fact.visibility" % what, code)
    _clean_ids(value.get("distributed_to"), "%s.fact.distributed_to" % what, code)


def _reject_foreign_command(paths, behavior):
    if behavior["source"] != "command":
        return
    allowed = _protagonist_ids(paths)
    if behavior["actor"] in allowed:
        return
    raise EngineError(
        "behavior_command_not_hers",
        "a command determines only the protagonist behavior, not %s" % behavior["actor"],
    )


def _protagonist_ids(paths):
    found = []
    current = read_json_optional(paths.segment_current)
    if isinstance(current, dict):
        parts = current.get("participants")
        if isinstance(parts, list) and parts:
            first = str(parts[0]).strip()
            if first:
                found.append(first)
    folder = paths.protagonist_compartments
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            if path.is_file() and path.stem not in found:
                found.append(path.stem)
    return found


def _reject_occupancy(behavior, rows):
    keys = _occupancy_pairs(behavior)
    if not keys:
        return
    span = _behavior_span(behavior)
    for other in rows:
        if other.get("status") not in ACTIVE:
            continue
        shared = keys & _occupancy_pairs(other)
        if not shared:
            continue
        flag = _spans_overlap(span, _behavior_span(other))
        if flag is False:
            continue
        kind, value = sorted(shared)[0]
        if flag is None:
            detail = "behavior %s and %s both occupy %s %s and their times cannot be compared" % (
                behavior["id"],
                other["id"],
                kind,
                value,
            )
        else:
            detail = "behavior %s and %s both occupy %s %s" % (
                behavior["id"],
                other["id"],
                kind,
                value,
            )
        raise EngineError("behavior_occupancy_conflict", detail)


def _occupancy_pairs(behavior):
    found = set()
    occupancy = behavior.get("occupancy") if isinstance(behavior, dict) else None
    if not isinstance(occupancy, dict):
        return found
    for key in OCCUPANCY_KEYS:
        value = occupancy.get(key)
        if isinstance(value, str) and value.strip():
            found.add((key, value))
    return found


def _reject_clone(behavior, rows):
    span = _behavior_span(behavior)
    for other in rows:
        if other.get("status") not in ACTIVE or other.get("actor") != behavior["actor"]:
            continue
        flag = _spans_overlap(span, _behavior_span(other))
        if flag is None:
            raise EngineError(
                "behavior_time_incomparable",
                "behavior %s cannot be compared with behavior %s" % (behavior["id"], other["id"]),
            )
        if flag:
            raise EngineError(
                "behavior_hard_conflict",
                "behavior %s overlaps behavior %s for the same actor" % (behavior["id"], other["id"]),
            )


def _yield_axis(paths, day, behavior, evidence):
    segments = day.get("segments") if isinstance(day, dict) else None
    if not isinstance(segments, list):
        raise EngineError("invalid_behavior", "day.json segments must be a list")
    span = _behavior_span(behavior)
    hard_hits = []
    held = []
    yielding = []
    for seg in segments:
        if not isinstance(seg, dict) or seg.get("status") == "elapsed":
            continue
        if "node_class" not in seg:
            continue
        kind = seg.get("node_class")
        if kind not in NODE_CLASSES:
            raise EngineError(
                "invalid_behavior",
                "node %s node_class is not a node class" % seg.get("id"),
            )
        node_span = _closed_span(seg.get("start"), seg.get("end"))
        flag = _spans_overlap(span, node_span)
        if flag is None:
            raise EngineError(
                "behavior_time_incomparable",
                "behavior %s cannot be compared with node %s" % (behavior["id"], seg.get("id")),
            )
        if not flag:
            continue
        if kind in IMMOVABLE:
            hard_hits.append((seg, kind, None))
            continue
        if kind == "framework":
            hardened = _framework_hardened(paths, seg)
            if hardened:
                hard_hits.append((seg, "hard", hardened))
                continue
            try:
                _require_release(paths, evidence, seg.get("id"))
            except EngineError as err:
                if err.code == "invalid_replan":
                    raise EngineError("invalid_behavior", err.detail)
                held.append((seg, err.detail))
                continue
            yielding.append((seg, evidence))
            continue
        yielding.append((seg, None))
    if hard_hits:
        seg, kind, hardened = hard_hits[0]
        label = "user node" if kind == "user" else "hard node"
        suffix = " (%s)" % hardened if hardened else ""
        raise EngineError(
            "behavior_hard_conflict",
            "behavior %s overlaps %s %s%s" % (behavior["id"], label, seg.get("id"), suffix),
        )
    if held:
        seg, detail = held[0]
        raise EngineError(
            "behavior_framework_held",
            "framework node %s release condition not met: %s" % (seg.get("id"), detail),
        )
    if not yielding:
        return None, []
    return _apply_yields(day, behavior, yielding, segments)


def _framework_hardened(paths, node):
    try:
        return _hardened_detail(paths, node, "")
    except EngineError as err:
        raise EngineError("invalid_behavior", err.detail)


def _apply_yields(day, behavior, yielding, segments):
    new_start = _end_string(behavior)
    if not new_start:
        node_id = yielding[0][0].get("id")
        raise EngineError(
            "behavior_yield_uncomputable",
            "behavior %s has no end to place after node %s" % (behavior["id"], node_id),
        )
    plans = []
    for seg, evidence in yielding:
        span = interval_of(seg.get("start"), seg.get("end"))
        if span is None:
            raise EngineError(
                "behavior_yield_uncomputable",
                "node %s window cannot be computed" % seg.get("id"),
            )
        duration = span[2] - span[1]
        new_end = end_from_duration(new_start, duration)
        moved = _closed_span(new_start, new_end)
        if new_end is None or moved is None:
            raise EngineError(
                "behavior_yield_uncomputable",
                "node %s cannot move after behavior %s" % (seg.get("id"), behavior["id"]),
            )
        plans.append((seg, evidence, new_end, moved))
    _reject_bad_landing(behavior, plans, segments)
    new_day = copy.deepcopy(day)
    by_id = {}
    for seg in new_day.get("segments") or []:
        if isinstance(seg, dict):
            by_id[seg.get("id")] = seg
    traces = []
    for seg, evidence, new_end, _moved in plans:
        target = by_id.get(seg.get("id"))
        trace = {
            "node_id": seg.get("id"),
            "node_class": seg.get("node_class"),
            "from": {"start": seg.get("start"), "end": seg.get("end")},
            "to": {"start": new_start, "end": new_end},
        }
        if evidence is not None:
            trace["release_evidence"] = copy.deepcopy(evidence)
        target["start"] = new_start
        target["end"] = new_end
        target.setdefault("behavior_yields", [])
        stored = copy.deepcopy(trace)
        stored["behavior_id"] = behavior["id"]
        target["behavior_yields"].append(stored)
        traces.append(trace)
    new_day["version"] = int(new_day.get("version") or 0) + 1
    return new_day, traces


def _reject_bad_landing(behavior, plans, segments):
    moved = {seg.get("id"): span for seg, _evidence, _end, span in plans}
    for seg, _evidence, _end, span in plans:
        for other in segments:
            if not isinstance(other, dict) or other.get("status") == "elapsed":
                continue
            if other.get("id") == seg.get("id") or "node_class" not in other:
                continue
            other_span = moved.get(other.get("id"))
            if other_span is None:
                other_span = _closed_span(other.get("start"), other.get("end"))
            flag = _spans_overlap(span, other_span)
            if not flag:
                continue
            kind = other.get("node_class")
            if kind in IMMOVABLE:
                label = "user node" if kind == "user" else "hard node"
                raise EngineError(
                    "behavior_hard_conflict",
                    "behavior %s would move node %s onto %s %s"
                    % (behavior["id"], seg.get("id"), label, other.get("id")),
                )
            raise EngineError(
                "behavior_yield_uncomputable",
                "behavior %s would move node %s onto node %s"
                % (behavior["id"], seg.get("id"), other.get("id")),
            )


def _find(doc, behavior_id):
    for row in doc["behaviors"]:
        if row["id"] == behavior_id:
            return row
    raise EngineError("missing_file", "no behavior %s" % behavior_id)


def _require_character(paths, character_id):
    path = paths.character(character_id)
    if not path.is_file():
        raise EngineError(
            "missing_character_file",
            "missing character file for %s" % character_id,
        )


def _check_id(value, kind, code):
    if not isinstance(value, str) or not value.strip() or value in (".", ".."):
        raise EngineError(code, "invalid %s id" % kind)
    if "/" in value or "\\" in value:
        raise EngineError(code, "invalid %s id" % kind)
    return value


def _is_due(behavior, world_time):
    end = _due_point(behavior)
    now = _point(world_time)
    if end is None or now is None or end[0] != now[0]:
        return False
    return end[1] <= now[1]


def _due_point(behavior):
    form = behavior.get("time_form")
    params = behavior.get("time_params") if isinstance(behavior.get("time_params"), dict) else {}
    if form == "instant":
        return _point(params.get("at"))
    if form in ("continuous", "periodic"):
        return _point(params.get("end"))
    return None


def _end_string(behavior):
    form = behavior.get("time_form")
    params = behavior.get("time_params") if isinstance(behavior.get("time_params"), dict) else {}
    if form == "instant":
        return end_from_duration(params.get("at"), 1)
    if form in ("continuous", "periodic"):
        return params.get("end")
    return None


def _behavior_span(behavior):
    form = behavior.get("time_form")
    params = behavior.get("time_params") if isinstance(behavior.get("time_params"), dict) else {}
    if form == "open":
        point = _point(params.get("start"))
        if point is None:
            return None
        return ("open", point[0], point[1])
    if form == "instant":
        end = end_from_duration(params.get("at"), 1)
        return _closed_span(params.get("at"), end)
    if form in ("continuous", "periodic"):
        return _closed_span(params.get("start"), params.get("end"))
    return None


def _closed_span(start, end):
    span = interval_of(start, end)
    if span is None:
        return None
    return ("closed", span[0], span[1], span[2])


def _spans_overlap(left, right):
    if left is None or right is None:
        return None
    if left[1] != right[1]:
        return None
    if left[0] == "open" and right[0] == "open":
        return True
    if left[0] == "open":
        return right[3] > left[2]
    if right[0] == "open":
        return left[3] > right[2]
    return _overlaps((left[1], left[2], left[3]), (right[1], right[2], right[3]))
