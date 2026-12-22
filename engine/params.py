"""Character parameter data model (baselines, engine-owned current, ledger).

This module is the write path for current values. Operators supply baselines
on character files and pair baselines in pairs.json. Current values are
initialised from baselines and then only moved by engine ledger entries.
Minute-tick formulas are out of scope here.
"""

from __future__ import annotations

import copy

from engine.errors import EngineError
from engine.schema import (
    is_iso8601,
    nonempty_text,
    require_keys,
    require_list,
    require_object,
)


# Personal parameters that live on a character. Pair parameters do not.
PERSONAL_PARAMS = (
    "libido",
    "shame",
    "fatigue",
    "sleepiness",
    "alertness",
    "tension",
    "pleasure",
)
# Required baseline keys on the character params block. Missing personal
# parameters default to 0 at initialisation (fatigue, tension, pleasure).
BASELINE_PARAMS = ("libido", "shame", "sleepiness", "alertness")
ZERO_DEFAULT_PARAMS = ("fatigue", "tension", "pleasure")
PAIR_PARAMS = ("obedience", "intimacy", "suspicion")

CYCLE_NONE = "none"
OWNED_BY = "engine"
INIT_FORMULA = "init: current = baseline"
INIT_TIMESTAMP = "init"
PARAM_MIN = 0
PARAM_MAX = 100

# Param-regime stamps live in engine.schema (lowest layer);
# re-exported here for param-side callers.
from engine.schema import CURRENT_PARAM_VERSION, CHAN_FAMILY, is_chan_family  # noqa: E402,F401

LEDGER_FIELDS = ("timestamp", "parameter", "delta", "formula", "fact_ref")
PAIR_LEDGER_FIELDS = ("timestamp", "from", "to", "parameter", "delta", "formula", "fact_ref")


def clamp_param(value):
    """Clamp a numeric parameter into 0..100."""
    if value < PARAM_MIN:
        return PARAM_MIN
    if value > PARAM_MAX:
        return PARAM_MAX
    return value


def validate_character_params(character, what="character"):
    """Require a complete params block. Error code: incomplete_params.

    The block must carry baselines (the four required keys), a non-empty
    sensitivity table, and an explicit cycle (integer days or "none").
    """
    code = "incomplete_params"
    require_object(character, what, code=code)
    if "params" not in character:
        raise EngineError(code, "%s missing params block" % what)
    block = require_object(character.get("params"), "%s.params" % what, code=code)
    _validate_baselines(block.get("baselines"), "%s.params.baselines" % what, code)
    _validate_sensitivity(block.get("sensitivity"), "%s.params.sensitivity" % what, code)
    _validate_cycle(block.get("cycle") if "cycle" in block else _MISSING, "%s.params.cycle" % what, code)
    return True


_MISSING = object()


def _validate_baselines(baselines, what, code):
    mapping = require_object(baselines, what, code=code)
    missing = [key for key in BASELINE_PARAMS if key not in mapping]
    if missing:
        raise EngineError(code, "%s missing: %s" % (what, ", ".join(missing)))
    extra = [key for key in mapping if key not in BASELINE_PARAMS]
    if extra:
        raise EngineError(code, "%s unknown keys: %s" % (what, ", ".join(extra)))
    for key in BASELINE_PARAMS:
        _require_param_int(mapping[key], "%s.%s" % (what, key), code)
    return mapping


def _validate_sensitivity(sensitivity, what, code):
    mapping = require_object(sensitivity, what, code=code)
    if not mapping:
        raise EngineError(code, "%s is empty" % what)
    for part, value in mapping.items():
        if not isinstance(part, str) or not part.strip():
            raise EngineError(code, "%s has an empty part name" % what)
        if not _is_nonbool_number(value) or value < 0:
            raise EngineError(
                code, "%s.%s must be a number >= 0" % (what, part)
            )
    return mapping


def _validate_cycle(cycle, what, code):
    if cycle is _MISSING:
        raise EngineError(code, "%s missing" % what)
    if cycle == CYCLE_NONE:
        return CYCLE_NONE
    if type(cycle) is int and cycle >= 1:
        return cycle
    raise EngineError(
        code, "%s must be a positive integer (days) or %r" % (what, CYCLE_NONE)
    )


def _require_param_int(value, what, code):
    if type(value) is not int or value < PARAM_MIN or value > PARAM_MAX:
        raise EngineError(
            code,
            "%s must be an integer %s..%s" % (what, PARAM_MIN, PARAM_MAX),
        )
    return value


def _is_nonbool_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_pairs_document(obj, what="pairs.json"):
    """Shape-check operator pair baselines. Error code: invalid_pairs."""
    code = "invalid_pairs"
    require_object(obj, what, code=code)
    rows = require_list(obj.get("pairs"), "%s.pairs" % what, code=code)
    seen = []
    for i, row in enumerate(rows):
        label = "%s.pairs[%s]" % (what, i)
        require_object(row, label, code=code)
        require_keys(row, ("from", "to") + PAIR_PARAMS, label, code=code)
        src = nonempty_text(row["from"], "%s.from" % label, code=code)
        dst = nonempty_text(row["to"], "%s.to" % label, code=code)
        if src == dst:
            raise EngineError(code, "%s from and to are the same" % label)
        key = (src, dst)
        if key in seen:
            raise EngineError(code, "duplicate pair %s -> %s" % (src, dst))
        seen.append(key)
        for param in PAIR_PARAMS:
            _require_param_int(row[param], "%s.%s" % (label, param), code)
    if "constants" in obj:
        validate_pair_constants(obj.get("constants"), "%s.constants" % what, code=code)
    return True


def personal_baselines_from_block(block):
    """Map every personal parameter to its baseline (missing keys → 0)."""
    block = block if isinstance(block, dict) else {}
    listed = block.get("baselines") if isinstance(block.get("baselines"), dict) else {}
    values = {}
    for param in PERSONAL_PARAMS:
        if param in listed:
            values[param] = listed[param]
        else:
            values[param] = 0
    return values


def initial_personal_state(character, timestamp=INIT_TIMESTAMP):
    """Engine-owned current file: current = baselines, ledger = init rows."""
    validate_character_params(character)
    cid = str(character["id"])
    values = personal_baselines_from_block(character.get("params"))
    ledger = []
    for param in PERSONAL_PARAMS:
        ledger.append(
            _ledger_entry(
                timestamp=timestamp,
                parameter=param,
                delta=values[param],
                formula=INIT_FORMULA,
                fact_ref="baselines.%s" % param,
            )
        )
    return {
        "owned_by": OWNED_BY,
        "character_id": cid,
        "current": values,
        "ledger": ledger,
    }


def validate_pair_constants(raw, what="pairs constants", code="invalid_pairs"):
    """Shape-check declared constant pair parameters.

    Shape: {from: {to: {parameter: value}}}. A constant parameter is
    pinned: no fact settlement and no params record may change it.
    """
    if raw is None:
        return {}
    require_object(raw, what, code=code)
    constants = {}
    for src, targets in raw.items():
        src = nonempty_text(src, "%s from-id" % what, code=code)
        require_object(targets, "%s.%s" % (what, src), code=code)
        cleaned_targets = {}
        for dst, cell in targets.items():
            dst = nonempty_text(dst, "%s to-id" % what, code=code)
            if src == dst:
                raise EngineError(
                    code, "%s %s -> %s is the same" % (what, src, dst)
                )
            require_object(cell, "%s.%s.%s" % (what, src, dst), code=code)
            cleaned_cell = {}
            for param, value in cell.items():
                if param not in PAIR_PARAMS:
                    raise EngineError(
                        code,
                        "%s.%s.%s is not a pair param: %s"
                        % (what, src, dst, param),
                    )
                cleaned_cell[param] = _require_param_int(
                    value, "%s.%s.%s.%s" % (what, src, dst, param), code
                )
            cleaned_targets[dst] = cleaned_cell
        constants[src] = cleaned_targets
    return constants


def pair_constant_keys(constants):
    """Flatten a constants map to a set of (from, to, parameter)."""
    keys = set()
    for src, targets in (constants or {}).items():
        for dst, cell in (targets or {}).items():
            for param in cell or {}:
                keys.add((str(src), str(dst), str(param)))
    return keys


def initial_pairs_state(pairs_doc, timestamp=INIT_TIMESTAMP):
    """Engine-owned pair currents, one init ledger row per cell."""
    if pairs_doc is None:
        pairs_doc = {"pairs": []}
    validate_pairs_document(pairs_doc)
    current = {}
    ledger = []
    for row in pairs_doc.get("pairs") or []:
        src = str(row["from"])
        dst = str(row["to"])
        current.setdefault(src, {})
        cell = {}
        for param in PAIR_PARAMS:
            cell[param] = row[param]
            ledger.append(
                _pair_ledger_entry(
                    timestamp=timestamp,
                    src=src,
                    dst=dst,
                    parameter=param,
                    delta=row[param],
                    formula=INIT_FORMULA,
                    fact_ref="pairs.%s.%s.%s" % (src, dst, param),
                )
            )
        current[src][dst] = cell
    return {
        "owned_by": OWNED_BY,
        "current": current,
        "ledger": ledger,
        "constants": validate_pair_constants(pairs_doc.get("constants")),
    }


def replay_personal_ledger(ledger):
    """Replay personal ledger entries from 0. Result is clamped 0..100."""
    current = {param: 0 for param in PERSONAL_PARAMS}
    if not isinstance(ledger, list):
        raise EngineError("invalid_params_state", "ledger must be a list")
    for i, entry in enumerate(ledger):
        _validate_ledger_entry(entry, "ledger[%s]" % i)
        param = entry["parameter"]
        if param not in PERSONAL_PARAMS:
            raise EngineError(
                "invalid_params_state",
                "ledger[%s].parameter is not a personal param: %s" % (i, param),
            )
        current[param] = clamp_param(current[param] + entry["delta"])
    return current


def replay_pairs_ledger(ledger):
    """Replay pair ledger entries from 0. Result is nested from→to→params."""
    current = {}
    if not isinstance(ledger, list):
        raise EngineError("invalid_params_state", "pairs ledger must be a list")
    for i, entry in enumerate(ledger):
        _validate_pair_ledger_entry(entry, "ledger[%s]" % i)
        src = str(entry["from"])
        dst = str(entry["to"])
        param = entry["parameter"]
        current.setdefault(src, {})
        current[src].setdefault(dst, {p: 0 for p in PAIR_PARAMS})
        cell = current[src][dst]
        cell[param] = clamp_param(cell.get(param, 0) + entry["delta"])
    return current


def currents_match(left, right):
    """True when two current maps are numerically equal."""
    return left == right


def apply_personal_record(state, record, timestamp=None):
    """Append one personal ledger row and update current. Returns new state."""
    state = copy.deepcopy(state) if isinstance(state, dict) else {}
    _assert_engine_owned(state, "params state")
    cid = nonempty_text(record.get("character_id"), "character_id", code="invalid_params_record")
    if str(state.get("character_id")) != str(cid):
        raise EngineError(
            "invalid_params_record",
            "record character_id %s does not match state %s"
            % (cid, state.get("character_id")),
        )
    param = record.get("parameter")
    if param not in PERSONAL_PARAMS:
        raise EngineError(
            "invalid_params_record",
            "parameter is not a personal param: %s" % param,
        )
    delta = _require_delta(record.get("delta"), "delta")
    formula = nonempty_text(record.get("formula"), "formula", code="invalid_params_record")
    fact_ref = nonempty_text(record.get("fact_ref"), "fact_ref", code="invalid_params_record")
    ts = _record_timestamp(record, timestamp)
    current = state.setdefault("current", {p: 0 for p in PERSONAL_PARAMS})
    if param not in current:
        current[param] = 0
    current[param] = clamp_param(current[param] + delta)
    state.setdefault("ledger", []).append(
        _ledger_entry(
            timestamp=ts,
            parameter=param,
            delta=delta,
            formula=formula,
            fact_ref=fact_ref,
        )
    )
    return state


def apply_pair_record(state, record, timestamp=None):
    """Append one pair ledger row and update current. Returns new state."""
    state = copy.deepcopy(state) if isinstance(state, dict) else {
        "owned_by": OWNED_BY,
        "current": {},
        "ledger": [],
    }
    _assert_engine_owned(state, "pairs state")
    src = nonempty_text(record.get("from"), "from", code="invalid_params_record")
    dst = nonempty_text(record.get("to"), "to", code="invalid_params_record")
    if src == dst:
        raise EngineError("invalid_params_record", "from and to are the same")
    param = record.get("parameter")
    if param not in PAIR_PARAMS:
        raise EngineError(
            "invalid_params_record",
            "parameter is not a pair param: %s" % param,
        )
    constants = (state.get("constants") or {}).get(src) or {}
    if param in (constants.get(dst) or {}):
        raise EngineError(
            "pair_constant",
            "pair %s -> %s %s is constant" % (src, dst, param),
        )
    delta = _require_delta(record.get("delta"), "delta")
    formula = nonempty_text(record.get("formula"), "formula", code="invalid_params_record")
    fact_ref = nonempty_text(record.get("fact_ref"), "fact_ref", code="invalid_params_record")
    ts = _record_timestamp(record, timestamp)
    current = state.setdefault("current", {})
    current.setdefault(src, {})
    current[src].setdefault(dst, {p: 0 for p in PAIR_PARAMS})
    cell = current[src][dst]
    cell[param] = clamp_param(cell.get(param, 0) + delta)
    state.setdefault("ledger", []).append(
        _pair_ledger_entry(
            timestamp=ts,
            src=src,
            dst=dst,
            parameter=param,
            delta=delta,
            formula=formula,
            fact_ref=fact_ref,
        )
    )
    return state


def validate_personal_state(state, character_id=None):
    """Shape-check an engine-owned personal state file."""
    code = "invalid_params_state"
    require_object(state, "params state", code=code)
    _assert_engine_owned(state, "params state")
    cid = nonempty_text(state.get("character_id"), "character_id", code=code)
    if character_id is not None and str(character_id) != str(cid):
        raise EngineError(code, "character_id mismatch")
    current = require_object(state.get("current"), "current", code=code)
    for param in PERSONAL_PARAMS:
        if param not in current:
            raise EngineError(code, "current missing %s" % param)
        _require_param_int(current[param], "current.%s" % param, code)
    extra = [key for key in current if key not in PERSONAL_PARAMS]
    if extra:
        raise EngineError(code, "current unknown keys: %s" % ", ".join(extra))
    ledger = require_list(state.get("ledger"), "ledger", code=code)
    for i, entry in enumerate(ledger):
        _validate_ledger_entry(entry, "ledger[%s]" % i)
    replayed = replay_personal_ledger(ledger)
    if replayed != {k: current[k] for k in PERSONAL_PARAMS}:
        raise EngineError(
            "params_ledger_mismatch",
            "replayed current does not match state file for %s" % cid,
        )
    return True


def validate_pairs_state(state):
    """Shape-check an engine-owned pairs state file."""
    code = "invalid_params_state"
    require_object(state, "pairs state", code=code)
    _assert_engine_owned(state, "pairs state")
    current = require_object(state.get("current"), "current", code=code)
    for src, targets in current.items():
        nonempty_text(src, "current from-id", code=code)
        require_object(targets, "current.%s" % src, code=code)
        for dst, cell in targets.items():
            nonempty_text(dst, "current to-id", code=code)
            require_object(cell, "current.%s.%s" % (src, dst), code=code)
            for param in PAIR_PARAMS:
                if param not in cell:
                    raise EngineError(
                        code, "current.%s.%s missing %s" % (src, dst, param)
                    )
                _require_param_int(
                    cell[param], "current.%s.%s.%s" % (src, dst, param), code
                )
    ledger = require_list(state.get("ledger"), "ledger", code=code)
    for i, entry in enumerate(ledger):
        _validate_pair_ledger_entry(entry, "ledger[%s]" % i)
    replayed = replay_pairs_ledger(ledger)
    if replayed != current:
        raise EngineError(
            "params_ledger_mismatch",
            "replayed pair current does not match state file",
        )
    if "constants" in state:
        validate_pair_constants(state.get("constants"), "pairs constants", code=code)
    return True


def classify_params_record(record):
    """Return 'personal' or 'pair' for a params record payload."""
    require_object(record, "params record", code="invalid_params_record")
    has_char = "character_id" in record
    has_pair = "from" in record or "to" in record
    if has_char and has_pair:
        raise EngineError(
            "invalid_params_record",
            "record must be personal (character_id) or pair (from/to), not both",
        )
    if has_char:
        return "personal"
    if "from" in record and "to" in record:
        return "pair"
    raise EngineError(
        "invalid_params_record",
        "record needs character_id, or from and to",
    )


def character_rel_is_character_file(rel):
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    return len(parts) >= 2 and parts[0] == "characters" and parts[-1].endswith(".json")


def _ledger_entry(timestamp, parameter, delta, formula, fact_ref):
    return {
        "timestamp": timestamp,
        "parameter": parameter,
        "delta": delta,
        "formula": formula,
        "fact_ref": fact_ref,
    }


def _pair_ledger_entry(timestamp, src, dst, parameter, delta, formula, fact_ref):
    return {
        "timestamp": timestamp,
        "from": src,
        "to": dst,
        "parameter": parameter,
        "delta": delta,
        "formula": formula,
        "fact_ref": fact_ref,
    }


def _validate_ledger_entry(entry, what):
    code = "invalid_params_state"
    require_object(entry, what, code=code)
    require_keys(entry, LEDGER_FIELDS, what, code=code)
    nonempty_text(entry.get("timestamp"), "%s.timestamp" % what, code=code)
    nonempty_text(entry.get("parameter"), "%s.parameter" % what, code=code)
    _require_delta(entry.get("delta"), "%s.delta" % what, code=code)
    nonempty_text(entry.get("formula"), "%s.formula" % what, code=code)
    nonempty_text(entry.get("fact_ref"), "%s.fact_ref" % what, code=code)


def _validate_pair_ledger_entry(entry, what):
    code = "invalid_params_state"
    require_object(entry, what, code=code)
    require_keys(entry, PAIR_LEDGER_FIELDS, what, code=code)
    nonempty_text(entry.get("timestamp"), "%s.timestamp" % what, code=code)
    nonempty_text(entry.get("from"), "%s.from" % what, code=code)
    nonempty_text(entry.get("to"), "%s.to" % what, code=code)
    param = entry.get("parameter")
    if param not in PAIR_PARAMS:
        raise EngineError(code, "%s.parameter is not a pair param: %s" % (what, param))
    _require_delta(entry.get("delta"), "%s.delta" % what, code=code)
    nonempty_text(entry.get("formula"), "%s.formula" % what, code=code)
    nonempty_text(entry.get("fact_ref"), "%s.fact_ref" % what, code=code)


def _require_delta(value, what, code="invalid_params_record"):
    if type(value) is not int:
        raise EngineError(code, "%s must be an integer" % what)
    return value


def _record_timestamp(record, fallback):
    ts = record.get("timestamp")
    if ts is None or ts == "":
        return fallback if fallback else INIT_TIMESTAMP
    if not isinstance(ts, str) or not ts.strip():
        raise EngineError("invalid_params_record", "timestamp must be a non-empty string")
    if ts != INIT_TIMESTAMP and not is_iso8601(ts):
        # Free-form clock tokens (Day 1, T0) are accepted as operator timestamps.
        return ts
    return ts


def _assert_engine_owned(state, what):
    if not isinstance(state, dict) or state.get("owned_by") != OWNED_BY:
        raise EngineError(
            "invalid_params_state",
            "%s must be engine-owned (owned_by=%r)" % (what, OWNED_BY),
        )
