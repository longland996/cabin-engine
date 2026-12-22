"""Contractual field checks for layout files and command payloads."""

import copy
import hashlib
import json
import re
from datetime import datetime, timezone

from engine import abc as abc_mod
from engine import axes as ss_mod
from engine import config as config_mod
from engine.errors import EngineError
from engine.willingness import (
    contest_probability,
    empty_personal,
    ledger,
    pair_cell,
    require_base_attitude,
    require_citations,
)


# Param-regime stamps (basis.param_version). The channel family
# derives stimulus channels/shame from landed coordinates; older or
# unstamped segments recompute under the legacy regime.
CHAN_FAMILY = ("2.1", "2.2")
CURRENT_PARAM_VERSION = "2.2"


def is_chan_family(param_version):
    return param_version in CHAN_FAMILY


WORLD_FIELDS = (
    "version",
    "world_time",
    "last_settled_time",
    "current_segment_id",
    "characters",
    "unresolved",
)
DAY_FIELDS = ("date", "version", "segments")
CHARACTER_FIELDS = ("id", "profile", "psych_state", "relations")
SEEDS_FIELDS = ("pools",)
PAIRS_FIELDS = ("pairs",)
SEGMENT_FIELDS = (
    "segment_id",
    "start",
    "end",
    "activity",
    "environment",
    "participants",
    "status",
    "basis",
    "direction",
    "grains",
    "state_audit",
    "seed_screening",
    "steps",
    "segment_end_sync",
    "verification",
)
STATE_PARTS = ("psych", "physio", "clothing", "situation")
COMPARTMENT_KEYS = ("ledger", "drives", "frozen_beats")
DAY_STATUSES = ("pending", "current", "elapsed")
NODE_CLASSES = ("hard", "user", "framework", "flexible")
PERCEIVABLE_KINDS = ("words", "action")
STEP_FIELDS = ("start", "end", "action", "outcome")
GRAIN_FIELDS = ("index", "window", "target")
MEMORY_FIELDS = ("time", "text")
DRIVE_SOURCE_KINDS = (
    "profile_section",
    "psych_state",
    "relations",
    "memory",
    "segment_start_state",
)
# world.json top-level keys treated as the snapshot state area. `version`
# and `current_segment_id` are pipeline metadata, not narrative state.
# Character-scoped keys of world.characters[<id>] (contractually the four
# STATE_PARTS) are also accepted as segment_start_state refs.
SEGMENT_START_STATE_WORLD_KEYS = ("world_time", "last_settled_time", "unresolved")
# Q32 terminal states. Counterparty passivity is intentionally absent:
# the shape layer rejects it. Attempt text is not scanned.
GOAL_TERMINAL_STATES = (
    "achieved",
    "stopped_by_character_derivation",
    "window_closed",
)
# Direction state inventory: pack vocabulary (config.state_inventory).
# Names outside the inventory are rejected wherever a state field is
# validated; config.non_intimate_states never make a segment intimate.
def state_inventory():
    rows = config_mod.current().get("state_inventory") or []
    return tuple(str(r) for r in rows) or ("conversation", "negotiation", "rest")


def non_intimate_states():
    rows = config_mod.current().get("non_intimate_states") or []
    return frozenset(str(r) for r in rows)


def intimate_states():
    return frozenset(state_inventory()) - non_intimate_states()

_LIMIT_ANALYSIS_FIELDS = (
    "ceiling_anchor",
    "ceiling_level",
    "combination",
    "combination_sources",
)
_COMBINATION_FIELDS = ("state", "level")
_COMBINATION_SOURCE_FIELDS = (
    "state",
    "character_id",
    "scene_basis",
    "archive_ref",
)
_TIME_BUDGET_FIELDS = (
    "total_min",
    "per_grain",
    "unallocated_min",
    "allocation_note",
)
_TIME_BUDGET_GRAIN_FIELDS = ("grain", "planned_min", "actual_min")
_EXCITEMENT_FIELDS = ("state", "excitement", "satiety", "updated_at_grain")
_OPEN_GOAL_REQUIRED = ("goal_id", "target", "permission_scope", "owner")
_ATTEMPT_FIELDS = ("method", "perceived_outcome", "at")


def require_object(obj, what, code="invalid_json"):
    if not isinstance(obj, dict):
        raise EngineError(code, "%s must be an object" % what)
    return obj


def require_list(obj, what, code="invalid_json"):
    if not isinstance(obj, list):
        raise EngineError(code, "%s must be a list" % what)
    return obj


def require_keys(obj, keys, what, code="missing_fields"):
    require_object(obj, what, code=code)
    missing = [k for k in keys if k not in obj]
    if missing:
        raise EngineError(code, "%s missing: %s" % (what, ", ".join(missing)))
    return obj


def nonempty_text(value, what, code="missing_fields"):
    if value is None:
        raise EngineError(code, "%s is empty" % what)
    text = value if isinstance(value, str) else str(value)
    if not text.strip():
        raise EngineError(code, "%s is empty" % what)
    return text


def fields_for_layout_path(rel):
    """Return required top-level keys for a layout-relative path, or None."""
    rel = rel.replace("\\", "/")
    name = rel.split("/")[-1]
    parts = rel.split("/")
    if name == "world.json":
        return WORLD_FIELDS
    if name == "day.json":
        return DAY_FIELDS
    if name == "seeds.json":
        return SEEDS_FIELDS
    if rel.replace("\\", "/") == "pairs.json":
        return PAIRS_FIELDS
    if len(parts) >= 2 and parts[0] == "characters" and name.endswith(".json"):
        return CHARACTER_FIELDS
    if name == "segment_current.json":
        return SEGMENT_FIELDS
    if (
        len(parts) >= 2
        and parts[0] == "archive"
        and name.startswith("segment_")
        and name.endswith(".json")
    ):
        return SEGMENT_FIELDS
    return None


def validate_imported_json(rel, obj):
    rel_norm = rel.replace("\\", "/")
    if rel_norm == "appointments.json":
        validate_appointments(obj)
        return
    if rel_norm == "perturbations.json":
        validate_perturbations_document(obj)
        return
    if rel_norm == "behaviors.json":
        from engine.behaviors import validate_document

        validate_document(obj)
        raise EngineError(
            "invalid_mapping",
            "behaviors.json is engine-owned and cannot be imported",
        )
    if rel_norm == "pairs.json":
        from engine.params import validate_pairs_document

        validate_pairs_document(obj)
        return
    fields = fields_for_layout_path(rel)
    if fields is None:
        if not isinstance(obj, (dict, list)):
            raise EngineError("invalid_json", "%s: expected object or list" % rel)
        _validate_imported_work_basis(rel, obj)
        return
    require_keys(obj, fields, rel, code="missing_fields")
    if fields is WORLD_FIELDS:
        _validate_world(obj)
    elif fields is DAY_FIELDS:
        _validate_day(obj)
    elif fields is CHARACTER_FIELDS:
        _validate_character(obj)
    elif fields is SEEDS_FIELDS:
        _validate_seeds(obj)
    elif fields is SEGMENT_FIELDS:
        _validate_segment_shape(obj)


def _validate_imported_work_basis(rel, obj):
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    if len(parts) >= 3 and parts[0] == "work" and parts[-1] == "basis.json":
        validate_basis_open_goals(obj)
        if isinstance(obj, dict) and "excitement_satiety" in obj:
            validate_excitement_satiety(obj.get("excitement_satiety"))
        validate_basis_constraint_field(obj)
        direction = obj.get("direction") if isinstance(obj, dict) else None
        if isinstance(direction, dict) and isinstance(direction.get("limit_analysis"), dict):
            validate_structured_limit_analysis(direction["limit_analysis"])


def _validate_world(obj):
    if not isinstance(obj.get("characters"), dict):
        raise EngineError("missing_fields", "world.json characters must be an object")
    if not isinstance(obj.get("unresolved"), list):
        raise EngineError("missing_fields", "world.json unresolved must be a list")
    for cid, summary in obj["characters"].items():
        if not isinstance(summary, dict):
            raise EngineError("missing_fields", "world character %s summary" % cid)
        missing = [p for p in STATE_PARTS if p not in summary]
        if missing:
            raise EngineError(
                "missing_fields",
                "world character %s missing: %s" % (cid, ", ".join(missing)),
            )


def _validate_day(obj):
    segs = require_list(obj.get("segments"), "day.json segments", code="missing_fields")
    for i, seg in enumerate(segs):
        require_keys(
            seg,
            ("id", "start", "end", "activity", "participants", "status"),
            "day.json segments[%s]" % i,
            code="missing_fields",
        )
        if seg["status"] not in DAY_STATUSES:
            raise EngineError(
                "missing_fields",
                "day.json segments[%s] status must be pending|current|elapsed" % i,
            )
        require_list(
            seg["participants"],
            "day.json segments[%s].participants" % i,
            code="missing_fields",
        )


def _validate_character(obj):
    require_object(obj.get("profile"), "profile", code="missing_fields")
    require_object(obj.get("relations"), "relations", code="missing_fields")
    # v1.80: `memory` moved to the record store (the file carries a
    # `records` pointer instead).  A legacy inline array is still
    # shape-checked when present.
    if obj.get("memory") is not None:
        mem = require_list(obj.get("memory"), "memory", code="missing_fields")
        for i, entry in enumerate(mem):
            require_keys(entry, MEMORY_FIELDS, "memory[%s]" % i, code="missing_fields")
    if obj.get("records") is not None and not isinstance(obj.get("records"), str):
        raise EngineError("missing_fields", "records must be a path string")
    from engine.params import validate_character_params

    validate_character_params(obj)


TENDENCY_CATEGORIES = ("passive_exposure", "multi_participant", "deepening")

_TENDENCY_FIELDS = (
    "id",
    "category",
    "mechanism",
    "scene_requires",
    "character_fit",
    "cost_note",
)


def _validate_tendencies(obj):
    """Validate the optional tendencies section of seeds.json (V23).

    Returns the set of tendency ids. Tendency entries are mechanism-level
    options a participant may reach for mid-segment; unlike pool entries
    they are never ignited, carry no probability and name no executor.
    """
    tendencies = obj.get("tendencies")
    ids = set()
    if tendencies is None:
        return ids
    require_list(tendencies, "seeds.json tendencies", code="missing_fields")
    for i, entry in enumerate(tendencies):
        what = "tendencies[%s]" % i
        require_object(entry, what, code="missing_fields")
        require_keys(entry, _TENDENCY_FIELDS, what, code="missing_fields")
        if entry["category"] not in TENDENCY_CATEGORIES:
            raise EngineError(
                "missing_fields", "%s.category is not a tendency category" % what
            )
        for field in ("mechanism", "character_fit", "cost_note"):
            if not isinstance(entry[field], str) or not entry[field].strip():
                raise EngineError(
                    "missing_fields", "%s.%s must be non-empty text" % (what, field)
                )
        scene = require_list(
            entry["scene_requires"], "%s.scene_requires" % what, code="missing_fields"
        )
        for tag in scene:
            if not isinstance(tag, str) or not tag.strip():
                raise EngineError(
                    "missing_fields",
                    "%s.scene_requires must be non-empty strings" % what,
                )
        tid = entry["id"]
        if not isinstance(tid, str) or not tid.strip() or tid in ids:
            raise EngineError(
                "missing_fields", "%s.id is empty or duplicated" % what
            )
        ids.add(tid)
    return ids


def tendency_entries(seeds_doc):
    """Map tendency id -> entry for a seeds.json document ({} if absent)."""
    out = {}
    if isinstance(seeds_doc, dict):
        for entry in seeds_doc.get("tendencies") or []:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                out[entry["id"]] = entry
    return out


def _validate_seed_rows(rows, what, dormant_entry=False):
    """Per-actor selection rows: {actor, b_range, a, gates,
    rate_override?, encounter?}. Rows may be empty only for
    candidate-seat entries, whose seats are pre-listed in the shell
    basis at open."""
    rows = require_list(rows, what, code="missing_fields")
    seen = set()
    for k, row in enumerate(rows):
        rwhat = "%s[%s]" % (what, k)
        require_object(row, rwhat, code="missing_fields")
        actor = row.get("actor")
        if not isinstance(actor, str) or not actor.strip() or actor in seen:
            raise EngineError(
                "missing_fields", "%s.actor is empty or duplicated" % rwhat
            )
        seen.add(actor)
        a_list = require_list(row.get("a"), "%s.a" % rwhat, code="missing_fields")
        if not a_list or any(a not in ("A1", "A2", "A3") for a in a_list):
            raise EngineError(
                "missing_fields",
                "%s.a must be a non-empty subset of A1/A2/A3" % rwhat,
            )
        rng = row.get("b_range")
        if rng is None:
            if not dormant_entry:
                raise EngineError(
                    "missing_fields",
                    "%s.b_range is required unless the entry is a "
                    "dormant-track entry" % rwhat,
                )
        elif (
            not isinstance(rng, list)
            or len(rng) != 2
            or not all(_is_strict_int(v) for v in rng)
            or not 0 <= rng[0] <= rng[1] <= 10
        ):
            raise EngineError(
                "missing_fields",
                "%s.b_range must be [min, max] with 0<=min<=max" % rwhat,
            )
        gates = row.get("gates")
        if gates is not None:
            require_list(gates, "%s.gates" % rwhat, code="missing_fields")
            if any(not isinstance(g, str) for g in gates):
                raise EngineError(
                    "missing_fields", "%s.gates must be strings" % rwhat
                )
        rate = row.get("rate_override")
        if rate is not None and (
            not isinstance(rate, (int, float))
            or isinstance(rate, bool)
            or not 0 < rate <= 1
        ):
            raise EngineError(
                "missing_fields",
                "%s.rate_override must be a number in (0, 1]" % rwhat,
            )
        if "encounter" in row and not isinstance(row["encounter"], bool):
            raise EngineError(
                "missing_fields", "%s.encounter must be a boolean" % rwhat
            )
    return rows


def _validate_seed_entry_abc(entry, what):
    """Validate an entry's ignition abc block (rows form).

    {a: [A1/A2/A3...], b_range: [min, max], rows: [{actor, b_range,
    a, gates, rate_override?, encounter?}]}. Rows may be empty for
    candidate-seat entries. Entries without an abc block are legacy
    and unconstrained. Dormant-track entries carry a `sleep` block
    {axis: "Z", z_min?} and no abc.b_range / row b_range: their
    grading caliber is the Z axis alone.
    """
    sleep = entry.get("sleep")
    if sleep is not None:
        require_object(sleep, "%s.sleep" % what, code="missing_fields")
        if sleep.get("axis") != "Z":
            raise EngineError(
                "missing_fields", "%s.sleep.axis must be Z" % what
            )
        if sleep.get("z_min") is not None:
            ss_mod.parse_rung(
                sleep["z_min"], "Z", 999, "%s.sleep.z_min" % what
            )
    abc = entry.get("abc")
    if abc is None:
        return
    require_object(abc, "%s.abc" % what, code="missing_fields")
    a_list = require_list(abc.get("a"), "%s.abc.a" % what, code="missing_fields")
    if not a_list or any(a not in ("A1", "A2", "A3") for a in a_list):
        raise EngineError(
            "missing_fields", "%s.abc.a must be a non-empty subset of A1/A2/A3" % what
        )
    if len(set(a_list)) != len(a_list):
        raise EngineError("missing_fields", "%s.abc.a duplicates an A class" % what)
    rng = abc.get("b_range")
    if rng is None:
        if sleep is None:
            raise EngineError(
                "missing_fields",
                "%s.abc.b_range is required unless the entry is a "
                "dormant-track entry" % what,
            )
    elif (
        not isinstance(rng, list)
        or len(rng) != 2
        or not all(_is_strict_int(v) for v in rng)
        or not 0 <= rng[0] <= rng[1] <= 10
    ):
        raise EngineError(
            "missing_fields", "%s.abc.b_range must be [min, max] with 0<=min<=max" % what
        )
    if sleep is not None and rng is not None:
        raise EngineError(
            "missing_fields",
            "%s is a dormant-track entry and must not carry abc.b_range "
            "(dual caliber)" % what,
        )
    _validate_seed_rows(
        abc.get("rows"), "%s.abc.rows" % what, dormant_entry=sleep is not None
    )


def _validate_seeds(obj):
    tendency_ids = _validate_tendencies(obj)
    pools = require_list(obj.get("pools"), "seeds.json pools", code="missing_fields")
    for i, pool in enumerate(pools):
        # Per-pool probability is abolished: the ignition
        # formula p = 0.2 + 0.3 * libido/100 is the only threshold and
        # the engine never reads a pool probability. A legacy field
        # still present in an old document is ignored, not consulted.
        require_keys(
            pool,
            ("pool_id", "entries"),
            "pools[%s]" % i,
            code="missing_fields",
        )
        entries = require_list(pool["entries"], "pools[%s].entries" % i, code="missing_fields")
        for j, entry in enumerate(entries):
            require_object(entry, "pools[%s].entries[%s]" % (i, j), code="missing_fields")
            if "id" not in entry:
                raise EngineError(
                    "missing_fields", "pools[%s].entries[%s] missing id" % (i, j)
                )
            for flag in ("escalated", "requires_intimacy"):
                if flag in entry and not isinstance(entry[flag], bool):
                    raise EngineError(
                        "missing_fields",
                        "pools[%s].entries[%s].%s must be a boolean" % (i, j, flag),
                    )
            if "named_person" in entry and not isinstance(entry["named_person"], str):
                raise EngineError(
                    "missing_fields",
                    "pools[%s].entries[%s].named_person must be a string" % (i, j),
                )
            if entry.get("requires_intimacy") is True and not entry.get("named_person"):
                raise EngineError(
                    "missing_fields",
                    "pools[%s].entries[%s].requires_intimacy needs a named_person"
                    % (i, j),
                )
            _validate_seed_entry_abc(entry, "pools[%s].entries[%s]" % (i, j))
            refs = entry.get("tendency_refs")
            if refs is not None:
                require_list(
                    refs,
                    "pools[%s].entries[%s].tendency_refs" % (i, j),
                    code="missing_fields",
                )
                for ref in refs:
                    if not isinstance(ref, str) or ref not in tendency_ids:
                        raise EngineError(
                            "missing_fields",
                            "pools[%s].entries[%s].tendency_refs names unknown "
                            "tendency %s" % (i, j, ref),
                        )


def _validate_segment_shape(obj):
    require_list(obj.get("participants"), "participants", code="missing_fields")
    basis = require_object(obj.get("basis"), "basis", code="missing_fields")
    require_object(obj.get("direction"), "direction", code="missing_fields")
    require_list(obj.get("grains"), "grains", code="missing_fields")
    require_list(obj.get("steps"), "steps", code="missing_fields")
    validate_basis_open_goals(basis)
    if "excitement_satiety" in basis:
        validate_excitement_satiety(basis.get("excitement_satiety"))
    validate_basis_constraint_field(basis, segment=obj)
    direction = obj.get("direction")
    if isinstance(direction, dict) and isinstance(direction.get("limit_analysis"), dict):
        validate_structured_limit_analysis(direction["limit_analysis"])
    grains = obj.get("grains")
    if isinstance(grains, list) and _grains_declare_duration(grains):
        validate_grains(grains, obj.get("start"), obj.get("end"))


# C12B direction-record keys. They are judgment records, not tiers.
# `limit_analysis` stays a non-tier for the same reason as before.
C12B_DIRECTION_FIELDS = (
    "state_analysis",
    "state_analysis_note",
    "grade_rationales",
    "forward_selection",
    "adversarial_review",
)
# Ceiling-certificate direction-record keys (2026-12-02, simplified
# 2026-12-07): the ceiling is certified by one feasible route.
# Grading asks only how a tier can be done — there is no rejection
# record, so the 2026-12-02 `tier_rejections` key is legacy: it is
# kept in the non-tier key set so a stored record carrying it is not
# misread as a tier, and it is ignored by every gate. Judgment
# records, not tiers, like the C12B keys.
DIRECTION_PROOF_FIELDS = (
    "ceiling_tier",
    "ceiling_route",
    "tier_rejections",
)
_DIRECTION_NON_TIER_KEYS = frozenset(
    (
        "limit_analysis",
        "mechanism_families",
        "next_step_targets",
        "abc_columns",
        "actors",
        "s_ceiling",
        "z_ceiling",
    )
    + C12B_DIRECTION_FIELDS
    + DIRECTION_PROOF_FIELDS
)

# v1.84 consumption contract: an intent answers every record the
# engine pushed at its actor (pushed_response), and a close-time
# derivation outlook is a structured object, not prose.
PUSHED_RESPONSE_DISPOSITIONS = ("acted_on", "repriced", "not_applicable")
OUTLOOK_NEXT_STEP_KINDS = ("next_rung", "new_form")
OUTLOOK_LESSONS_LIMIT = 200
GIST_LIMIT = 80


def validate_outlook_object(outlook, what, code="derivation_missing"):
    """Validate the structured derivation outlook (v1.84).

    outlook = {lessons (<=200 chars), next_step: {kind, text}, gist
    (<=80 chars)}. The split is the record shape that stops route
    copying: lessons carry what was learned, next_step must name the
    next rung or a new form — the previous route restated as the
    plan has no cell to live in.
    """
    require_object(outlook, what, code=code)
    lessons = nonempty_text(outlook.get("lessons"), "%s.lessons" % what, code=code)
    if len(lessons) > OUTLOOK_LESSONS_LIMIT:
        raise EngineError(
            code,
            "%s.lessons is %s chars; the limit is %s"
            % (what, len(lessons), OUTLOOK_LESSONS_LIMIT),
        )
    next_step = outlook.get("next_step")
    require_object(next_step, "%s.next_step" % what, code=code)
    if next_step.get("kind") not in OUTLOOK_NEXT_STEP_KINDS:
        raise EngineError(
            code,
            "%s.next_step.kind must be one of %s"
            % (what, ", ".join(OUTLOOK_NEXT_STEP_KINDS)),
        )
    nonempty_text(next_step.get("text"), "%s.next_step.text" % what, code=code)
    # v1.87: next_step may carry a coordinate target {a, b, c}; shape
    # is checked here, table existence where the table is loaded.
    target = next_step.get("target")
    if target is not None:
        require_object(target, "%s.next_step.target" % what, code=code)
        if target.get("a") not in ("A1", "A2", "A3"):
            raise EngineError(
                code, "%s.next_step.target.a must be A1/A2/A3" % what
            )
        for key in ("b", "c"):
            if not _is_strict_int(target.get(key)) or target[key] < 0:
                raise EngineError(
                    code,
                    "%s.next_step.target.%s must be an integer >= 0" % (what, key),
                )
    gist = nonempty_text(outlook.get("gist"), "%s.gist" % what, code=code)
    if len(gist) > GIST_LIMIT:
        raise EngineError(
            code,
            "%s.gist is %s chars; the limit is %s" % (what, len(gist), GIST_LIMIT),
        )
    return True
# A ceiling_route shorter than this is a gesture, not a route.
DIRECTION_PROOF_MIN_ROUTE_CHARS = 20


def validate_direction(direction):
    require_object(direction, "direction", code="invalid_direction")
    la = direction.get("limit_analysis")
    # A string is the legacy shape and stays on the non-empty check.
    # An object is the structured shape and is validated in full.
    if isinstance(la, dict):
        validate_structured_limit_analysis(la)
    elif not isinstance(la, str) or not la.strip():
        raise EngineError("invalid_direction", "missing limit_analysis")
    tiers = [k for k in direction if k not in _DIRECTION_NON_TIER_KEYS]
    if len(tiers) < 3:
        raise EngineError("invalid_direction", "direction missing a tier")
    for k in tiers:
        v = direction[k]
        if v is None or (isinstance(v, str) and not v.strip()):
            raise EngineError("invalid_direction", "empty tier %s" % k)


def direction_has_proof_fields(direction):
    """True when a direction object carries a ceiling certificate.

    The mark is ceiling_tier or ceiling_route. A direction with
    neither predates the gate and is exempt from close and verify.
    A legacy tier_rejections key on its own is not a mark: grading
    no longer records rejections (2026-12-07), so the field is
    ignored wherever it survives and never drags a stored record
    into validation.
    """
    return isinstance(direction, dict) and any(
        key in direction for key in ("ceiling_tier", "ceiling_route")
    )


def validate_direction_proof(direction, required):
    """Ceiling-certificate gate for a direction record (2026-12-07).

    Grading asks only how a tier can be done: the adopted ceiling
    tier passes by exhibiting ONE semantic route (`ceiling_route` —
    the actor's own means + scene physics, including any reachable
    private subspace and the transfer route into it + the act in its
    most economical form) that meets the four logic standards. The
    ceiling is the highest tier for which such a route can be
    written. There is no rejection record: tiers above the ceiling
    are not justified, no missing element is named, and a legacy
    `tier_rejections` key is ignored — never validated, at any gate.

    The proof route certifies the ceiling and nothing else, and it
    is not served to participants: it is not a script, not a grain
    target, not a beat-path premise, and not a landing-audit
    baseline. How the act is carried out is re-derived by the
    participants inside the beats from beat-start facts.

    Gate position: `required` is armed only at set-direction. Close,
    precheck, and verify call with required=False: a record carrying
    no certificate key is exempt (no retroactive requirement), and a
    record carrying one is validated for tier + route only.

    Error codes: direction_proof_missing (no ceiling_tier, or no
    ceiling_route / a route too short to be a route).
    """
    if not isinstance(direction, dict) or not direction_has_proof_fields(direction):
        if required:
            raise EngineError(
                "direction_proof_missing",
                "direction carries no ceiling certificate: ceiling_tier "
                "and ceiling_route are required",
            )
        return
    ceiling = direction.get("ceiling_tier")
    if type(ceiling) is not int or ceiling < 0 or ceiling > 10:
        raise EngineError(
            "direction_proof_missing",
            "direction.ceiling_tier must be an integer 0..10",
        )
    route = direction.get("ceiling_route")
    if not isinstance(route, str) or len(route.strip()) < DIRECTION_PROOF_MIN_ROUTE_CHARS:
        raise EngineError(
            "direction_proof_missing",
            "direction.ceiling_route must state the feasible route "
            "for tier %s (at least %s characters)"
            % (ceiling, DIRECTION_PROOF_MIN_ROUTE_CHARS),
        )


def validate_grains(grains, start=None, end=None):
    if not isinstance(grains, list) or len(grains) != 5:
        raise EngineError("invalid_grains", "grains must have length exactly 5")
    for i, g in enumerate(grains):
        require_keys(g, GRAIN_FIELDS, "grains[%s]" % i, code="invalid_grains")
        if g["window"] is None or (isinstance(g["window"], str) and not str(g["window"]).strip()):
            raise EngineError("invalid_grains", "grains[%s].window is empty" % i)
        if g["target"] is None or (isinstance(g["target"], str) and not str(g["target"]).strip()):
            raise EngineError("invalid_grains", "grains[%s].target is empty" % i)
    # Grains that do not carry duration_min are the legacy shape.
    # The sum gate starts only when the new field appears.
    if not _grains_declare_duration(grains):
        return
    total = 0
    for i, g in enumerate(grains):
        if "duration_min" not in g:
            raise EngineError("invalid_grains", "grains[%s] missing duration_min" % i)
        total += _require_positive_int(
            g.get("duration_min"),
            "grains[%s].duration_min" % i,
            "invalid_grains",
        )
    length = segment_duration_minutes(start, end)
    if length is None or total != length:
        raise EngineError(
            "grain_duration_sum_mismatch",
            "duration_min sum %s != segment length in minutes (%s)" % (total, length),
        )


def validate_steps_complete(steps):
    require_list(steps, "steps", code="invalid_closing")
    for i, step in enumerate(steps):
        require_keys(step, STEP_FIELDS, "steps[%s]" % i, code="invalid_closing")
        for k in STEP_FIELDS:
            nonempty_text(step[k], "steps[%s].%s" % (i, k), code="invalid_closing")


def _require_positive_int(value, what, code):
    if type(value) is not int or value <= 0:
        raise EngineError(code, "%s must be an integer > 0" % what)
    return value


def _require_int_range(value, what, low, high, code):
    if type(value) is not int or value < low or value > high:
        raise EngineError(code, "%s must be an integer %s..%s" % (what, low, high))
    return value


def _require_q37_state(value, what, code):
    if not isinstance(value, str) or value not in state_inventory():
        raise EngineError(code, "%s is not an inventory state: %r" % (what, value))
    return value


def _grains_declare_duration(grains):
    """True when the grains layer is using the new duration_min field."""
    if not isinstance(grains, list):
        return False
    return any(isinstance(grain, dict) and "duration_min" in grain for grain in grains)


def segment_duration_minutes(start, end):
    """Whole minutes from start to end, or None when that span is not usable.

    Both instants must be ISO-8601 (the same rules as parse_iso8601: a
    trailing Z is UTC, a timestamp with no offset is UTC). The difference
    must be a positive whole number of minutes.
    """
    start_at = parse_iso8601(start)
    end_at = parse_iso8601(end)
    if start_at is None or end_at is None:
        return None
    span = end_at - start_at
    total_us = (
        span.days * 86400 * 1000000 + span.seconds * 1000000 + span.microseconds
    )
    minute_us = 60 * 1000000
    if total_us <= 0 or total_us % minute_us != 0:
        return None
    return total_us // minute_us


def limit_analysis_is_structured(direction):
    """True when limit_analysis is the structured object, not a legacy string."""
    return isinstance(direction, dict) and isinstance(direction.get("limit_analysis"), dict)


def direction_is_intimate(direction):
    """True when a structured combination names an intimate inventory state.

    negotiation and rest do not make a segment intimate. A legacy string
    limit_analysis is not intimate.
    """
    if not limit_analysis_is_structured(direction):
        return False
    combination = direction["limit_analysis"].get("combination")
    if not isinstance(combination, list):
        return False
    for item in combination:
        if isinstance(item, dict) and item.get("state") in intimate_states():
            return True
    return False


def validate_structured_limit_analysis(limit_analysis):
    """Shape-check a structured limit_analysis object.

    Error codes: invalid_direction for shape, range, and inventory misses;
    combination_source_missing when a combination state has no source;
    ceiling_mismatch when ceiling_level is not the max combination level.
    """
    code = "invalid_direction"
    require_keys(limit_analysis, _LIMIT_ANALYSIS_FIELDS, "limit_analysis", code=code)
    _require_nonempty_str(
        limit_analysis.get("ceiling_anchor"), "limit_analysis.ceiling_anchor", code
    )
    _require_int_range(
        limit_analysis.get("ceiling_level"),
        "limit_analysis.ceiling_level",
        0,
        10,
        code,
    )
    combination = require_list(
        limit_analysis.get("combination"), "limit_analysis.combination", code=code
    )
    if not combination:
        raise EngineError(code, "limit_analysis.combination is empty")
    states = []
    levels = []
    for i, item in enumerate(combination):
        what = "limit_analysis.combination[%s]" % i
        require_keys(item, _COMBINATION_FIELDS, what, code=code)
        states.append(_require_q37_state(item.get("state"), "%s.state" % what, code))
        levels.append(
            _require_int_range(item.get("level"), "%s.level" % what, 0, 10, code)
        )
    sources = require_list(
        limit_analysis.get("combination_sources"),
        "limit_analysis.combination_sources",
        code=code,
    )
    source_states = set()
    for i, item in enumerate(sources):
        what = "limit_analysis.combination_sources[%s]" % i
        require_keys(item, _COMBINATION_SOURCE_FIELDS, what, code=code)
        state = _require_q37_state(item.get("state"), "%s.state" % what, code)
        _require_nonempty_str(item.get("character_id"), "%s.character_id" % what, code)
        _require_nonempty_str(item.get("scene_basis"), "%s.scene_basis" % what, code)
        _require_nonempty_str(item.get("archive_ref"), "%s.archive_ref" % what, code)
        source_states.add(state)
    missing = []
    for state in states:
        if state not in source_states and state not in missing:
            missing.append(state)
    if missing:
        raise EngineError(
            "combination_source_missing",
            "combination states missing a source: %s" % ", ".join(missing),
        )
    max_level = max(levels)
    ceiling = limit_analysis.get("ceiling_level")
    if ceiling != max_level:
        raise EngineError(
            "ceiling_mismatch",
            "ceiling_level %s != max combination level %s" % (ceiling, max_level),
        )


def combination_state_set(segment):
    """Frozenset of combination state names, or None when not structured.

    Legacy string limit_analysis yields None. Levels, order, and repeated
    names do not change the set. A malformed combination yields None so a
    verify scan does not raise.
    """
    if not isinstance(segment, dict) or not limit_analysis_is_structured(
        segment.get("direction")
    ):
        return None
    combination = segment["direction"]["limit_analysis"].get("combination")
    if not isinstance(combination, list):
        return None
    states = []
    for item in combination:
        if not isinstance(item, dict):
            return None
        state = item.get("state")
        if not isinstance(state, str):
            return None
        states.append(state)
    return frozenset(states)


def _budget_grain_indexes(segment):
    """The five grain indexes time_budget.per_grain must cover."""
    grains = segment.get("grains") if isinstance(segment, dict) else None
    indexes = []
    if isinstance(grains, list):
        for grain in grains:
            if isinstance(grain, dict) and type(grain.get("index")) is int:
                indexes.append(grain["index"])
    if len(indexes) == 5:
        return indexes
    return [1, 2, 3, 4, 5]


def validate_time_budget(time_budget, segment):
    """Shape-check closing.time_budget. Error code: time_budget_invalid.

    per_grain must list each segment grain index once. The sum of
    actual_min plus unallocated_min must equal total_min. When
    unallocated_min is greater than 0, allocation_note must be a
    non-empty string.
    """
    code = "time_budget_invalid"
    require_object(time_budget, "time_budget", code=code)
    require_keys(time_budget, _TIME_BUDGET_FIELDS, "time_budget", code=code)
    total = time_budget.get("total_min")
    unallocated = time_budget.get("unallocated_min")
    if type(total) is not int:
        raise EngineError(code, "time_budget.total_min must be an integer")
    if type(unallocated) is not int:
        raise EngineError(code, "time_budget.unallocated_min must be an integer")
    per_grain = require_list(time_budget.get("per_grain"), "time_budget.per_grain", code=code)
    expected = _budget_grain_indexes(segment if isinstance(segment, dict) else {})
    got = []
    actual_sum = 0
    for i, item in enumerate(per_grain):
        what = "time_budget.per_grain[%s]" % i
        require_keys(item, _TIME_BUDGET_GRAIN_FIELDS, what, code=code)
        grain = item.get("grain")
        planned = item.get("planned_min")
        actual = item.get("actual_min")
        if type(grain) is not int:
            raise EngineError(code, "%s.grain must be an integer" % what)
        if type(planned) is not int:
            raise EngineError(code, "%s.planned_min must be an integer" % what)
        if type(actual) is not int:
            raise EngineError(code, "%s.actual_min must be an integer" % what)
        got.append(grain)
        actual_sum += actual
    if sorted(got) != sorted(expected):
        raise EngineError(
            code,
            "time_budget.per_grain covers %s, segment grains are %s"
            % (sorted(got), sorted(expected)),
        )
    if actual_sum + unallocated != total:
        raise EngineError(
            code,
            "actual sum %s + unallocated_min %s != total_min %s"
            % (actual_sum, unallocated, total),
        )
    note = time_budget.get("allocation_note")
    if unallocated > 0:
        if not isinstance(note, str) or not note.strip():
            raise EngineError(
                code, "allocation_note is required when unallocated_min > 0"
            )
    elif note is not None and not isinstance(note, str):
        raise EngineError(code, "time_budget.allocation_note must be a string or null")


def validate_closing_time_budget(closing, segment):
    """Require time_budget only when direction.limit_analysis is structured.

    A legacy string limit_analysis with no time_budget key is exempt.
    A present time_budget is validated on every segment.
    """
    direction = segment.get("direction") if isinstance(segment, dict) else None
    structured = limit_analysis_is_structured(direction)
    present = isinstance(closing, dict) and "time_budget" in closing
    if not present:
        if structured:
            raise EngineError(
                "time_budget_invalid",
                "time_budget is required when limit_analysis is structured",
            )
        return
    validate_time_budget(closing.get("time_budget"), segment)


def validate_excitement_satiety(value, code="invalid_excitement_satiety"):
    """Shape-check an excitement_satiety map. Absent fields are not passed here."""
    mapping = require_object(value, "excitement_satiety", code=code)
    for cid, rows in mapping.items():
        if not isinstance(cid, str) or not cid.strip():
            raise EngineError(code, "excitement_satiety character id is empty")
        what_rows = "excitement_satiety.%s" % cid
        parsed = require_list(rows, what_rows, code=code)
        for i, row in enumerate(parsed):
            what = "%s[%s]" % (what_rows, i)
            require_keys(row, _EXCITEMENT_FIELDS, what, code=code)
            _require_q37_state(row.get("state"), "%s.state" % what, code)
            _require_int_range(row.get("excitement"), "%s.excitement" % what, 0, 10, code)
            _require_int_range(row.get("satiety"), "%s.satiety" % what, 0, 10, code)
            _require_int_range(
                row.get("updated_at_grain"), "%s.updated_at_grain" % what, 1, 5, code
            )


def _state_tag_is_blank(step):
    if not isinstance(step, dict) or "state_tag" not in step:
        return True
    tag = step.get("state_tag")
    if tag is None:
        return True
    if isinstance(tag, str) and not tag.strip():
        return True
    return False


def validate_step_state_tags(steps, direction):
    """Close gate for steps[].state_tag.

    When the structured combination contains an intimate state, every step
    needs a non-empty state_tag (state_tag_missing). A tag that is present
    must be an inventory name (invalid_closing). A non-intimate segment,
    including a legacy string limit_analysis, does not require the field.
    """
    intimate = direction_is_intimate(direction)
    if not isinstance(steps, list):
        if intimate:
            raise EngineError("state_tag_missing", "steps missing state_tag")
        return
    for i, step in enumerate(steps):
        if _state_tag_is_blank(step):
            if intimate:
                raise EngineError("state_tag_missing", "steps[%s] missing state_tag" % i)
            if (
                isinstance(step, dict)
                and isinstance(step.get("state_tag"), str)
                and not step["state_tag"].strip()
            ):
                raise EngineError(
                    "invalid_closing",
                    "steps[%s].state_tag is not an inventory state" % i,
                )
            continue
        tag = step.get("state_tag")
        if not isinstance(tag, str) or tag not in state_inventory():
            raise EngineError(
                "invalid_closing",
                "steps[%s].state_tag is not an inventory state" % i,
            )


def validate_intent(intent):
    require_keys(
        intent,
        ("action_segment", "perceivable", "citations"),
        "intent",
        code="invalid_intent",
    )
    nonempty_text(intent["action_segment"], "action_segment", code="invalid_intent")
    perceivable = require_list(intent["perceivable"], "perceivable", code="invalid_intent")
    for i, item in enumerate(perceivable):
        require_keys(item, ("kind", "text"), "perceivable[%s]" % i, code="invalid_intent")
        if item["kind"] not in PERCEIVABLE_KINDS:
            raise EngineError(
                "invalid_intent",
                "perceivable[%s].kind must be words|action" % i,
            )
        nonempty_text(item["text"], "perceivable[%s].text" % i, code="invalid_intent")
    citations = require_list(intent["citations"], "citations", code="invalid_intent")
    for i, c in enumerate(citations):
        if not isinstance(c, str):
            raise EngineError("invalid_intent", "citations[%s] must be a string" % i)
    # v2.1 label surface: observation_tags enum + duration_form enum.
    _obs = intent.get("observation_tags")
    if _obs is not None:
        from engine.channels import OBSERVATION_TAGS
        _obs = require_list(_obs, "observation_tags", code="invalid_intent")
        for _tag in _obs:
            if _tag not in OBSERVATION_TAGS:
                raise EngineError(
                    "invalid_intent",
                    "observation_tags %r not in enum" % (_tag,))
    if intent.get("duration_form") is not None and intent["duration_form"] not in (
            "sustained", "intermittent"):
        raise EngineError(
            "invalid_intent", "duration_form must be sustained/intermittent")
    pushed = intent.get("pushed_response")
    if pushed is not None:
        pushed = require_list(pushed, "pushed_response", code="invalid_intent")
        for i, entry in enumerate(pushed):
            ewhat = "pushed_response[%s]" % i
            require_object(entry, ewhat, code="invalid_intent")
            nonempty_text(entry.get("ref"), "%s.ref" % ewhat, code="invalid_intent")
            if entry.get("disposition") not in PUSHED_RESPONSE_DISPOSITIONS:
                raise EngineError(
                    "invalid_intent",
                    "%s.disposition must be one of %s"
                    % (ewhat, ", ".join(PUSHED_RESPONSE_DISPOSITIONS)),
                )
            note = entry.get("note")
            if note is not None and not isinstance(note, str):
                raise EngineError(
                    "invalid_intent", "%s.note must be a string" % ewhat
                )


def validate_odds(odds):
    require_keys(odds, ("options", "weights", "basis"), "odds", code="invalid_odds")
    options = require_list(odds["options"], "options", code="invalid_odds")
    weights = require_list(odds["weights"], "weights", code="invalid_odds")
    require_list(odds["basis"], "basis", code="invalid_odds")
    if not options:
        raise EngineError("invalid_odds", "options is empty")
    if len(options) != len(weights):
        raise EngineError("invalid_odds", "options/weights length mismatch")
    for i, w in enumerate(weights):
        if not isinstance(w, (int, float)) or isinstance(w, bool):
            raise EngineError("invalid_odds", "weights[%s] must be a number" % i)
        if w < 0:
            raise EngineError("invalid_odds", "weights[%s] is negative" % i)
    if sum(weights) <= 0:
        raise EngineError("invalid_odds", "weights sum to 0")


def is_legacy_free_text_drive(drive):
    """True for old-style drives: a string, or an object with no source field."""
    if isinstance(drive, str):
        return True
    if isinstance(drive, dict) and "source" not in drive:
        return True
    return False


def classify_drive(drive, character, world, character_id):
    """Classify one drive as 'ok', 'legacy', or 'unresolvable'.

    Returns (status, reason). reason is set only for 'unresolvable'.
    """
    if isinstance(drive, str):
        return "legacy", None
    if not isinstance(drive, dict):
        return "unresolvable", "drive is not an object"
    if "source" not in drive:
        return "legacy", None
    source = drive.get("source")
    if not isinstance(source, dict):
        return "unresolvable", "source is not an object"
    kind = source.get("kind")
    ref = source.get("ref")
    if kind not in DRIVE_SOURCE_KINDS:
        return "unresolvable", "unknown source.kind"
    if not isinstance(ref, str) or not ref.strip():
        return "unresolvable", "source.ref missing"
    if not _drive_ref_resolves(kind, ref, character, world, character_id):
        return "unresolvable", "ref %s (%s) does not resolve" % (ref, kind)
    return "ok", None


def _drive_ref_resolves(kind, ref, character, world, character_id):
    character = character if isinstance(character, dict) else {}
    world = world if isinstance(world, dict) else {}
    if kind == "profile_section":
        profile = character.get("profile")
        return isinstance(profile, dict) and ref in profile
    if kind == "psych_state":
        return ref == "psych_state" and "psych_state" in character
    if kind == "relations":
        relations = character.get("relations")
        return isinstance(relations, dict) and ref in relations
    if kind == "memory":
        memory = character.get("memory")
        if not isinstance(memory, list):
            return False
        return _memory_ref_resolves(ref, memory)
    if kind == "segment_start_state":
        return _segment_start_state_resolves(ref, world, character_id)
    return False


def _memory_ref_resolves(ref, memory):
    if _is_int_token(ref):
        idx = int(ref)
        return 0 <= idx < len(memory)
    for entry in memory:
        if isinstance(entry, dict) and entry.get("time") is not None:
            if str(entry.get("time")) == ref:
                return True
    return False


def _is_int_token(ref):
    if not isinstance(ref, str) or ref == "":
        return False
    if ref[0] == "-":
        return len(ref) > 1 and ref[1:].isdigit()
    return ref.isdigit()


def _segment_start_state_resolves(ref, world, character_id):
    if ref in SEGMENT_START_STATE_WORLD_KEYS and ref in world:
        return True
    chars = world.get("characters")
    if isinstance(chars, dict):
        summary = chars.get(str(character_id))
        if isinstance(summary, dict) and ref in summary:
            return True
    return False


def is_iso8601(value):
    """True for an ISO-8601 date or datetime string.

    Accepts the forms `datetime.fromisoformat` accepts that start with
    `YYYY-MM-DD`, including a trailing `Z` or a numeric offset. Time-only
    strings and non-strings are rejected.
    """
    if not isinstance(value, str) or len(value) < 10:
        return False
    if not (
        value[4] == "-"
        and value[7] == "-"
        and value[:4].isdigit()
        and value[5:7].isdigit()
        and value[8:10].isdigit()
    ):
        return False
    if len(value) > 10 and value[10] not in ("T", "t", " "):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _require_nonempty_str(value, what, code):
    if not isinstance(value, str) or not value.strip():
        raise EngineError(code, "%s must be a non-empty string" % what)
    return value


def validate_open_goals(open_goals, code="invalid_open_goals"):
    """Shape-check a `basis.open_goals` list. An empty list is valid."""
    goals = require_list(open_goals, "basis.open_goals", code=code)
    seen = []
    for i, goal in enumerate(goals):
        what = "basis.open_goals[%s]" % i
        require_object(goal, what, code=code)
        for key in _OPEN_GOAL_REQUIRED:
            if key not in goal:
                raise EngineError(code, "%s missing %s" % (what, key))
        gid = _require_nonempty_str(goal["goal_id"], "%s.goal_id" % what, code)
        _require_nonempty_str(goal["target"], "%s.target" % what, code)
        _require_nonempty_str(
            goal["permission_scope"], "%s.permission_scope" % what, code
        )
        _require_nonempty_str(goal["owner"], "%s.owner" % what, code)
        if "window_closes_at" in goal and goal["window_closes_at"] is not None:
            if not is_iso8601(goal["window_closes_at"]):
                raise EngineError(
                    code,
                    "%s.window_closes_at must be an ISO-8601 string or null" % what,
                )
        if gid in seen:
            raise EngineError(code, "duplicate goal_id %s" % gid)
        seen.append(gid)
    return True


def validate_basis_open_goals(basis, code="invalid_open_goals"):
    """Write-path check. No-op when `open_goals` is absent.

    A present value must be a list. JSON null is not a list and is rejected
    here. Close treats null like an absent list so older files still close.
    """
    if not isinstance(basis, dict) or "open_goals" not in basis:
        return True
    return validate_open_goals(basis["open_goals"], code=code)


def validate_goal_attempts(open_goals, goal_attempts):
    """Close gate for Q32 attempt records.

    Absent, JSON null, or an empty `open_goals` skips the gate. The engine
    does not inspect attempt or citation text: counterparty passivity is
    blocked only because it is not one of `GOAL_TERMINAL_STATES`.
    """
    if open_goals is None:
        return True
    if isinstance(open_goals, list) and len(open_goals) == 0:
        return True
    code = "goal_attempts_incomplete"
    if not isinstance(open_goals, list):
        raise EngineError(code, "basis.open_goals must be a list")

    goal_ids = []
    for i, goal in enumerate(open_goals):
        if not isinstance(goal, dict):
            raise EngineError(code, "basis.open_goals[%s] must be an object" % i)
        gid = goal.get("goal_id")
        if not isinstance(gid, str) or not gid.strip():
            raise EngineError(code, "basis.open_goals[%s].goal_id missing" % i)
        if gid in goal_ids:
            raise EngineError(code, "duplicate open goal_id %s" % gid)
        goal_ids.append(gid)

    if not isinstance(goal_attempts, list):
        raise EngineError(code, "closing.goal_attempts must be a list")

    by_id = {}
    for i, rec in enumerate(goal_attempts):
        if not isinstance(rec, dict):
            raise EngineError(code, "goal_attempts[%s] must be an object" % i)
        gid = rec.get("goal_id")
        if not isinstance(gid, str) or not gid.strip():
            raise EngineError(code, "goal_attempts[%s].goal_id missing" % i)
        if gid in by_id:
            raise EngineError(code, "duplicate goal_attempts for %s" % gid)
        by_id[gid] = rec

    missing = [gid for gid in goal_ids if gid not in by_id]
    if missing:
        raise EngineError(code, "missing goal_attempts for %s" % ", ".join(missing))
    extras = [gid for gid in by_id if gid not in set(goal_ids)]
    if extras:
        raise EngineError(
            code, "goal_attempts not in open_goals: %s" % ", ".join(extras)
        )

    for gid in goal_ids:
        _validate_goal_attempt_record(by_id[gid], code)
    return True


def _validate_goal_attempt_record(rec, code):
    gid = rec.get("goal_id")
    attempts = rec.get("attempts")
    if not isinstance(attempts, list) or len(attempts) == 0:
        raise EngineError(code, "goal %s attempts must be a non-empty list" % gid)
    for i, att in enumerate(attempts):
        what = "goal %s attempts[%s]" % (gid, i)
        if not isinstance(att, dict):
            raise EngineError(code, "%s must be an object" % what)
        for field in _ATTEMPT_FIELDS:
            if field not in att:
                raise EngineError(code, "%s missing %s" % (what, field))
        _require_nonempty_str(att["method"], "%s.method" % what, code)
        _require_nonempty_str(
            att["perceived_outcome"], "%s.perceived_outcome" % what, code
        )
        if not is_iso8601(att["at"]):
            raise EngineError(code, "%s.at must be an ISO-8601 string" % what)
    state = rec.get("terminal_state")
    if state not in GOAL_TERMINAL_STATES:
        raise EngineError(
            code,
            "goal %s terminal_state must be one of %s"
            % (gid, ", ".join(GOAL_TERMINAL_STATES)),
        )
    has_citations = "terminal_citations" in rec and rec["terminal_citations"] is not None
    citations = rec.get("terminal_citations") if has_citations else None
    if has_citations:
        if not isinstance(citations, list):
            raise EngineError(code, "goal %s terminal_citations must be a list" % gid)
        for i, cite in enumerate(citations):
            _require_nonempty_str(
                cite, "goal %s terminal_citations[%s]" % (gid, i), code
            )
    if state == "stopped_by_character_derivation":
        if not isinstance(citations, list) or len(citations) == 0:
            raise EngineError(
                code,
                "goal %s terminal_citations must be a non-empty list" % gid,
            )


def validate_drive_provenance(items, characters, world):
    """Assemble-gate: every drive in every compartment must resolve.

    `items` is an iterable of (character_id, drives_list). Legacy free-text
    drives (no source) are unresolvable. Raises EngineError with code
    `unresolvable_drive`; detail lists `<char>[<index>]` for each offender.
    """
    bad = []
    characters = characters if isinstance(characters, dict) else {}
    for character_id, drives in items:
        cid = str(character_id)
        character = characters.get(cid) or {}
        if not isinstance(drives, list):
            continue
        for i, drive in enumerate(drives):
            status, _reason = classify_drive(drive, character, world, cid)
            if status != "ok":
                bad.append("%s[%s]" % (cid, i))
    if bad:
        raise EngineError("unresolvable_drive", ", ".join(bad))
    return True


# Q34 adopted tier → path count. The engine reads direction.adopted.
# It does not infer the tier from prose.
ADOPTED_TIER_PATHS = {"conservative": 1, "normal": 2, "open": 3}
# base_attitude is still one of these five. The pass line is the ledger total.
BEAT_SCORE_VALUES = (20, 40, 60, 80, 100)
BEAT_PASS_SCORE = 60
_BEAT_FROZEN_END = re.compile(r"^beat_([1-9][0-9]*)_frozen_end$")
_BEAT_FIELDS = ("grain", "paths", "adopted_path_id")
_PATH_FIELDS = (
    "path_id",
    "premise_facts",
    "assignments",
    "mechanism",
    "exclusion_note",
    "scores",
    "pk",
    "adopted",
    "mandatory_goal",
)
_PREMISE_FIELDS = ("fact", "established_at", "ref")
_EXCLUSION_FIELDS = ("excluded_path_ids", "mechanism_difference")
_SCORE_FIELDS = ("base_attitude", "citations")
_PK_FIELDS = (
    "non_passer",
    "passer",
    "roll_non_passer",
    "roll_passer",
    "non_passer_won",
)

# v1.99 contest + C-paving state machine. A segment stamped
# basis.contest_version="1.99" at open adjudicates every diced
# executor vs the protagonist with ONE contest per actor per beat: the
# probability from willingness.contest_probability (libido,
# obedience, both base attitudes — each parameter once), one
# deterministic roll, the protagonist win holds the current rung, the actor's win
# advances one rung. The same contest decides path adoption
# outcome (hold = the mild/hold path), the ABC landing rung and
# the axis-S rung; no second die is drawn for any of them. Segments
# without the stamp keep the legacy die_cap/descent form and
# verify exactly as before.
CONTEST_VERSION = "1.99"


def _contest_active(abc_ctx):
    return (
        isinstance(abc_ctx, dict)
        and abc_ctx.get("contest_version") == CONTEST_VERSION
    )


def draw_contest_roll(segment_id, grain, actor):
    """Deterministic contest roll, uniform 0..9999."""
    seed = "cabin-contest-v199|%s|%s|%s" % (segment_id, grain, actor)
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % 10000


def _contest_inputs(currents, protagonist, actor, scores):
    """Contest inputs at certification: the protagonist libido stock, the protagonist
    obedience toward the actor, both base attitudes from the
    adopted path's (or screening entry's) score rows."""
    personal = (currents or {}).get("personal") or {}
    libido = (personal.get(protagonist) or {}).get("libido") or 0
    cell = pair_cell(currents, protagonist, actor) or {}
    obedience = cell.get("obedience", 0)
    scores = scores or {}
    base_actor = (scores.get(actor) or {}).get("base_attitude")
    base_her = (scores.get(protagonist) or {}).get("base_attitude")
    return {
        "libido": libido,
        "obedience": obedience,
        "base_actor": base_actor if base_actor is not None else 80,
        "base_her": base_her if base_her is not None else 20,
    }


def _contest_outcome(segment_id, grain, actor, inputs):
    p = contest_probability(
        inputs["libido"], inputs["obedience"],
        inputs["base_actor"], inputs["base_her"],
    )
    roll = draw_contest_roll(segment_id, grain, actor)
    return p, roll, roll < p * 100


def _contest_state(abc_ctx):
    state = abc_ctx.get("contest_state")
    if not isinstance(state, dict):
        state = {}
        abc_ctx["contest_state"] = state
    return state


def _reset_contest_state(abc_ctx):
    """Beat-list entry point: paving state starts from the seed
    (prior certified grains at single-beat certification; empty
    when a whole segment's beats validate from scratch)."""
    if isinstance(abc_ctx, dict):
        abc_ctx["contest_state"] = dict(abc_ctx.get("contest_seed") or {})


def _contest_pair_excluded(abc_ctx, protagonist, non, passer):
    """Her duel against a diced executor leaves the pk list in a
    contest segment — the contest record is that duel."""
    if not _contest_active(abc_ctx):
        return False
    escalated = abc_ctx.get("escalated_actors") or []
    return (
        (non == protagonist and passer in escalated)
        or (passer == protagonist and non in escalated)
    )


def _contest_protagonist_won(abc_ctx, segment_id, grain, protagonist, actor,
                     currents, scores):
    """Her contest outcome vs one actor this beat, or None when
    the contest regime is off. Same roll as the landing contest;
    the threshold reads this context's base attitudes."""
    if not _contest_active(abc_ctx) or actor == protagonist:
        return None
    if segment_id is None:
        raise EngineError(
            "beat_record_invalid",
            "grain %s contest segment validated without segment id; "
            "the contest roll cannot be recomputed" % grain,
        )
    inputs = _contest_inputs(currents, protagonist, actor, scores)
    return _contest_outcome(segment_id, grain, actor, inputs)[2]


def adopted_tier_name(direction):
    """Return open|normal|conservative, or None when the field is absent.

    Only an exact `direction.adopted` value arms the beats.json gate.
    Older direction objects have no such value.
    """
    if not isinstance(direction, dict):
        return None
    name = direction.get("adopted")
    if name in ADOPTED_TIER_PATHS:
        return name
    return None


def segment_grain_indexes(segment):
    """Grain indexes a beat file must cover. Falls back to 1..5."""
    grains = segment.get("grains") if isinstance(segment, dict) else None
    indexes = []
    if isinstance(grains, list):
        for grain in grains:
            if not isinstance(grain, dict):
                continue
            idx = grain.get("index")
            if _is_strict_int(idx) and 1 <= idx <= 5:
                indexes.append(idx)
    if indexes:
        return indexes
    return [1, 2, 3, 4, 5]


def validate_beat_records(
    beats, participants, adopted_tier, grain_indexes=None, currents=None,
    tendency_options=None, require_initiative=False,
    require_adjudication=False, segment_id=None,
    require_mechanism_diversity=False, abc_ctx=None, axes_ctx=None,
    require_premise_clean=False, absent=None
):
    """Close/verify gate for one segment's beats.json list.

    Raises EngineError. Does not write. String equality is the only
    mechanism check: same text is `beat_duplicate_mechanism`. Whether two
    different strings are one mechanism with different detail is not
    decided here.

    Pass and the PK die use the willingness ledger. `currents` is
    `{personal, pairs}` from the engine state. None means every personal
    value is 0 and no pair cell is stored, so pair terms are 0 unless an
    initiator is named (a named initiator with no cell is obedience 0
    and intimacy 0). A hand-written `score` or `willingness` is rejected.

    `require_initiative` arms the per-participant initiative gate
    (Q30(10)): at multi_escalated certification time every beat record must
    carry `initiative_screening` adjudicating each present participant
    except the protagonist and the beat's main actor. Callers that
    re-validate stored records (close, verify) leave it off — a block
    that is present is still checked for consistency, but its absence
    is never a finding against an already-certified record.

    `require_adjudication` arms the stand-down gate (2026-12-07): at
    the same certification point, a beat record must carry either an
    adopted path or a valid `stand_down` block declaring that the main
    actor does not act this beat, priced channel by channel; a record
    with neither is `beat_unadjudicated`. A record carrying a
    `stand_down` block is shape-validated at every gate, but callers
    that re-validate stored records leave the requirement off — its
    absence is never a finding against an already-certified record.

    `require_mechanism_diversity` arms the mechanism-competition gate
    (2026-12-10, Q34(1) vs Q38(4) division of labor): at the same
    certification point, a beat with two or more paths must carry at
    least two distinct `mechanism_family` labels across its paths —
    the candidate paths compete by mechanism (which way of doing it),
    not by extent (how far it lands); a beat whose paths all sit in
    one family is rejected `path_mechanism_monopoly`. One-path
    (conservative) beats are exempt. Callers that re-validate stored
    records leave it off — records certified before the gate existed
    carry no family labels and are never retroactively rejected.

    Program-drawn PK (2026-12-10): a record stamped
    `pk_source="engine"` was finalized by `finalize_beat_records` at
    certification — its rolls are the program's draws. Validation of
    a stamped record recomputes every draw from `segment_id` and
    compares; a stamped record validated without the segment id is
    rejected, because its rolls cannot be proven. Unstamped records
    keep the legacy filed-roll contract and are checked as filed.
    """
    if adopted_tier not in ADOPTED_TIER_PATHS:
        raise EngineError(
            "beat_record_invalid",
            "direction.adopted must be open, normal, or conservative",
        )
    expected_paths = ADOPTED_TIER_PATHS[adopted_tier]
    records = require_list(beats, "beats.json", code="beat_record_invalid")
    # v1.98: absent encounter-pool candidates are not present; beat
    # assignments/scores/initiative cover present participants only.
    _absent = {str(x) for x in (absent or [])}
    people = [p for p in _participant_ids(participants) if p not in _absent]
    if not people:
        raise EngineError("beat_record_invalid", "beat records need participants")
    declared_options = set()
    if tendency_options:
        for opt in tendency_options:
            if isinstance(opt, dict) and isinstance(opt.get("entry_id"), str):
                declared_options.add(opt["entry_id"])
            elif isinstance(opt, str):
                declared_options.add(opt)
    expected_grains = list(grain_indexes) if grain_indexes else [1, 2, 3, 4, 5]
    if isinstance(abc_ctx, dict):
        abc_ctx["invite_state"] = {"refused": set(), "accepted": set()}
        abc_ctx["shared_knowledge"] = set()
    _reset_contest_state(abc_ctx)
    seen_grains = []
    beat_ctx = dict(axes_ctx) if isinstance(axes_ctx, dict) else axes_ctx
    for i, beat in enumerate(records):
        grain, woke_grain = _validate_one_beat(
            beat, people, expected_paths, i, currents, declared_options,
            require_initiative, require_adjudication, segment_id,
            require_mechanism_diversity, abc_ctx, beat_ctx,
            require_premise_clean=require_premise_clean
        )
        if woke_grain is not None:
            if not isinstance(beat_ctx, dict):
                beat_ctx = {}
            beat_ctx["prior_woke_grain"] = woke_grain
        if grain in seen_grains:
            raise EngineError(
                "beat_record_invalid",
                "duplicate beat for grain %s" % grain,
            )
        seen_grains.append(grain)
    if sorted(seen_grains) != sorted(expected_grains):
        raise EngineError(
            "beat_record_invalid",
            "beats cover grains %s, segment grains are %s"
            % (sorted(seen_grains), sorted(expected_grains)),
        )
    return True


def finalize_beat_records(
    beats, participants, adopted_tier, currents=None,
    tendency_options=None, segment_id=None, progression_bands=None,
    abc_ctx=None, axes_ctx=None, absent=None
):
    """Draw every PK roll and adjudicate adoption for submitted records.

    The program-drawn PK contract (2026-12-10): at `segment beats`
    certification the executor files scores, premises and assignments
    only — never rolls. This finalizer recomputes every ledger result
    from the filed scores, draws every duel (path PK, tendency
    screening PK, initiative rung PK) deterministically from the
    segment id, the grain, the duel context and the two parties,
    adjudicates pass / survival / adoption under the Q34 rules with
    those draws, and returns the complete records stamped
    pk_source="engine".

    Filed pk rows are not read; they are overwritten. Outcome fields
    the executor did file (a path's adopted / mandatory_goal, the
    beat's adopted_path_id, a screening entry's survived, an
    initiative entry's adopted_rung) must agree with the program
    adjudication or finalization rejects with the same codes the
    validators use; absent ones are filled. Score-row resistance_label are
    set from the adjudication: the tag is a program label and depends
    on adoption, which only the draw decides. The caller validates
    the finalized records with validate_beat_records before storing
    them; the executor reads the stored records back before writing
    step text.
    """
    if segment_id is None:
        raise EngineError(
            "beat_record_invalid", "program-drawn pk needs the segment id"
        )
    if adopted_tier not in ADOPTED_TIER_PATHS:
        raise EngineError(
            "beat_record_invalid",
            "direction.adopted must be open, normal, or conservative",
        )
    records = require_list(beats, "beats.json", code="beat_record_invalid")
    _absent = {str(x) for x in (absent or [])}
    people = [p for p in _participant_ids(participants) if p not in _absent]
    if not people:
        raise EngineError("beat_record_invalid", "beat records need participants")
    declared_options = set()
    if tendency_options:
        for opt in tendency_options:
            if isinstance(opt, dict) and isinstance(opt.get("entry_id"), str):
                declared_options.add(opt["entry_id"])
            elif isinstance(opt, str):
                declared_options.add(opt)
    out = []
    if isinstance(abc_ctx, dict):
        abc_ctx["invite_state"] = {"refused": set(), "accepted": set()}
        abc_ctx["shared_knowledge"] = set()
    _reset_contest_state(abc_ctx)
    beat_ctx = dict(axes_ctx) if isinstance(axes_ctx, dict) else axes_ctx
    for i, beat in enumerate(records):
        record = _finalize_one_beat(
            beat, people, i, currents, declared_options, segment_id,
            progression_bands, abc_ctx, beat_ctx
        )
        out.append(record)
        if record.get("woke_at_beat") is not None:
            if not isinstance(beat_ctx, dict):
                beat_ctx = {}
            beat_ctx["prior_woke_grain"] = record["woke_at_beat"]
    return out


# v1.95 simultaneous co-actors: actor_groups gives every co-present
# diced executor a first-class candidate path group with the actor's own
# adjudication (willingness/PK/stand_down), instead of one main
# path plus actor_landings appendages. Simultaneity is never
# forced: a group may stand down priced, and an actor who is not
# co-present this grain files no group at all — sequencing, when
# it happens, emerges from each cabin's pricing.
def _actor_groups_of(beat):
    groups = beat.get("actor_groups") if isinstance(beat, dict) else None
    return groups if isinstance(groups, list) and groups else None


def _check_actor_groups_shape(beat, participants, grain, abc_ctx=None):
    """Structural gate for actor_groups; returns the group list."""
    groups = _actor_groups_of(beat)
    if groups is None:
        return None
    if beat.get("paths") or beat.get("stand_down") is not None:
        raise EngineError(
            "actor_groups_invalid",
            "grain %s carries actor_groups beside top-level paths/"
            "stand_down; the per-actor form replaces the single-main-"
            "path form, it does not stack on it" % grain,
        )
    if len(groups) > 4:
        raise EngineError(
            "actor_groups_invalid",
            "grain %s actor_groups has %s entries; at most 4 actors"
            % (grain, len(groups)),
        )
    escalated_actors = (abc_ctx or {}).get("escalated_actors") or []
    present = ((beat.get("presence") or {}).get("present")) or []
    seen = set()
    for group in groups:
        require_object(group, "grain %s actor_group" % grain,
                       code="actor_groups_invalid")
        actor = group.get("actor")
        if (not isinstance(actor, str) or actor not in participants
                or actor == participants[0]):
            raise EngineError(
                "actor_groups_invalid",
                "grain %s actor_group actor %r is not a non-protagonist "
                "participant" % (grain, actor),
            )
        if actor in seen:
            raise EngineError(
                "actor_groups_invalid",
                "grain %s actor_groups duplicates %s" % (grain, actor),
            )
        seen.add(actor)
        if escalated_actors and actor not in escalated_actors:
            raise EngineError(
                "abc_actor_not_diced",
                "grain %s actor_group %s is not in the diced/task "
                "actor set %s" % (grain, actor, escalated_actors),
            )
        if present and actor not in present:
            raise EngineError(
                "actor_groups_invalid",
                "grain %s actor_group %s is not filed present this "
                "grain; a non-co-present actor files no group — the actor's "
                "absence is the actor's position decision, not a pre-scheduled "
                "slot" % (grain, actor),
            )
        has_paths = isinstance(group.get("paths"), list) and group["paths"]
        has_sd = group.get("stand_down") is not None
        if has_paths == has_sd:
            raise EngineError(
                "actor_groups_invalid",
                "grain %s actor_group %s must carry exactly one of "
                "paths / stand_down" % (grain, actor),
            )
        if has_sd:
            block = group["stand_down"]
            require_object(block, "grain %s %s stand_down" % (grain, actor),
                           code="beat_unadjudicated")
            channels = block.get("priced_channels")
            if (block.get("actor") not in (None, actor)
                    or not isinstance(channels, list) or not channels
                    or any(not isinstance(c, str) or not c.strip()
                           for c in channels)):
                raise EngineError(
                    "beat_unadjudicated",
                    "grain %s %s stand_down needs actor=%s and priced_"
                    "channels item by item" % (grain, actor, actor),
                )
            if group.get("adopted_path_id") is not None:
                raise EngineError(
                    "beat_unadjudicated",
                    "grain %s %s stand_down beside adopted_path_id"
                    % (grain, actor),
                )
    # Witness pricing: every other co-present group actor enters
    # this actor's consequence channels by public identity relation
    # only — never by knowledge of the other's escalated behavior.
    if len(groups) >= 2:
        for group in groups:
            actor = group["actor"]
            pricing = group.get("witness_pricing")
            covered = {}
            if isinstance(pricing, list):
                for entry in pricing:
                    if isinstance(entry, dict):
                        covered[str(entry.get("witness"))] = entry
            for other in seen:
                if other == actor:
                    continue
                entry = covered.get(other)
                if entry is None or any(
                    not isinstance(entry.get(k), str)
                    or not entry[k].strip()
                    for k in ("public_relation", "channel", "basis")
                ):
                    raise EngineError(
                        "witness_pricing_missing",
                        "grain %s actor_group %s carries no witness_"
                        "pricing for co-present %s: {witness, public_"
                        "relation, channel, basis} priced from the "
                        "public identity relation, not from knowledge "
                        "of the actor's behavior" % (grain, actor, other),
                    )
    return groups


def _require_actor_groups_coverage(beat, grain, abc_ctx):
    """Certification gate (armed via abc_ctx flag): when >=2 diced
    executors are co-present this grain, each must adjudicate
    through the actor's own actor_group. One main path for several
    co-present executors is the pre-partitioned form and refuses.
    """
    if not (abc_ctx or {}).get("require_actor_groups"):
        return
    escalated_actors = (abc_ctx or {}).get("escalated_actors") or []
    present = ((beat.get("presence") or {}).get("present")) or []
    co_present = [a for a in escalated_actors if a in present]
    if len(co_present) < 2:
        return
    groups = _actor_groups_of(beat) or []
    covered = {g.get("actor") for g in groups if isinstance(g, dict)}
    missing = [a for a in co_present if a not in covered]
    if missing:
        raise EngineError(
            "actor_groups_missing",
            "grain %s has co-present diced executors %s but no "
            "actor_group for %s; each co-present executor adjudicates "
            "through the actor's own path group or priced stand_down — one "
            "main path does not carry co-actors"
            % (grain, co_present, ", ".join(missing)),
        )


def _group_adopted(group):
    adopted_id = group.get("adopted_path_id")
    for path in group.get("paths") or []:
        if isinstance(path, dict) and path.get("path_id") == adopted_id:
            return path
    return None


def _finalize_path_group(paths, participants, grain, currents,
                         segment_id, context_prefix="", abc_ctx=None):
    """Draw PK + adjudicate adoption for one candidate path group.

    The legacy single-main-path beat is a group of one actor; an
    actor_group is the same machinery per co-present executor,
    draws keyed by actor so identical path_ids never collide.
    Returns (first_passing_index, results_by_path).
    """
    passed = []
    results_by_path = []
    for pi, path in enumerate(paths):
        pwhat = "grain %s paths[%s]" % (grain, pi)
        require_object(path, pwhat, code="beat_record_invalid")
        path_id = path.get("path_id")
        if not isinstance(path_id, str) or not path_id.strip():
            raise EngineError(
                "beat_record_invalid", "%s.path_id is empty" % pwhat
            )
        if "scores" not in path:
            raise EngineError(
                "beat_record_invalid", "%s missing scores" % pwhat
            )
        results = _validate_scores(
            path, participants, grain, path_id, currents, check_tags=False
        )
        non_passers = [pid for pid in participants if not results[pid]["passed"]]
        passers = [pid for pid in participants if results[pid]["passed"]]
        expected = [
            (non, passer) for non in non_passers for passer in passers
            if not _contest_pair_excluded(
                abc_ctx, participants[0], non, passer)
        ]
        path["pk"] = _drawn_pk_records(
            segment_id, grain,
            "path:%s%s" % (context_prefix, path_id), expected, results
        )
        won = {
            (row["non_passer"], row["passer"]): row["non_passer_won"]
            for row in path["pk"]
        }
        duelists = [
            non for non in non_passers
            if not passers or any((non, p) in won for p in passers)
        ]
        passed.append(not _pk_blocked(duelists, passers, won))
        results_by_path.append(results)
    first = None
    for i, ok in enumerate(passed):
        if ok:
            first = i
            break
    for i, path in enumerate(paths):
        path_id = path["path_id"]
        expect = first is not None and i == first
        _fill_adoption_flag(path, expect, grain, path_id, first, i)
        _fill_mandatory_flag(path, expect, grain, path_id)
        for pid in participants:
            entry = path["scores"][pid]
            tag = results_by_path[i][pid]["resistance_label"] if expect else None
            if tag is None:
                entry.pop("resistance_label", None)
            else:
                entry["resistance_label"] = tag
    return first, results_by_path


def _finalize_one_beat(
    beat, participants, index, currents, declared_options, segment_id,
    progression_bands=None, abc_ctx=None, axes_ctx=None
):
    what = "beats[%s]" % index
    record = copy.deepcopy(beat)
    require_object(record, what, code="beat_record_invalid")
    grain = record.get("grain")
    if not _is_strict_int(grain) or grain < 1 or grain > 5:
        raise EngineError(
            "beat_record_invalid",
            "%s.grain must be an integer 1..5" % what,
        )
    currents = _grain_currents(currents, grain)
    record["pk_source"] = PK_SOURCE_ENGINE
    _finalize_screening(
        record, participants, grain, declared_options, currents, segment_id,
        abc_ctx=abc_ctx,
    )
    _finalize_initiative(
        record, participants, grain, currents, segment_id,
        escalated_actors=(abc_ctx or {}).get("escalated_actors"),
        abc_ctx=abc_ctx,
    )
    groups = _check_actor_groups_shape(record, participants, grain, abc_ctx)
    if groups is not None:
        _require_actor_groups_coverage(record, grain, abc_ctx)
        group_decls = []
        adopted_paths = []
        for group in groups:
            actor = group["actor"]
            if group.get("stand_down") is not None:
                continue
            gpaths = group["paths"]
            for path in gpaths:
                if isinstance(path, dict) and path.get("extent_ladder") is not None:
                    raise EngineError(
                        "actor_groups_invalid",
                        "grain %s actor_group %s path carries extent_ladder; "
                        "group landings run on ABC coordinates" % (grain, actor),
                    )
            first, results_by_path = _finalize_path_group(
                gpaths, participants, grain, currents, segment_id,
                context_prefix="%s:" % actor, abc_ctx=abc_ctx,
            )
            expected_id = gpaths[first]["path_id"] if first is not None else None
            if "adopted_path_id" in group and group["adopted_path_id"] != expected_id:
                raise EngineError(
                    "beat_record_invalid",
                    "grain %s actor_group %s adopted_path_id does not name "
                    "the actor's first passing path" % (grain, actor),
                )
            group["adopted_path_id"] = expected_id
            if first is not None:
                group_decls.append(
                    (actor, gpaths[first], results_by_path[first]))
                adopted_paths.append(gpaths[first])
        record["adopted_path_id"] = None
        _finalize_abc_landing(
            record, adopted_paths, 0 if adopted_paths else None, [],
            participants, grain, segment_id, abc_ctx,
            group_decls=group_decls, currents=currents,
        )
        _axes_beat_check(
            record, adopted_paths, 0 if adopted_paths else None,
            participants, grain, segment_id, axes_ctx, finalize=True,
            currents=currents, abc_ctx=abc_ctx,
        )
        return record
    _require_actor_groups_coverage(record, grain, abc_ctx)
    if record.get("stand_down") is not None:
        _finalize_abc_landing(
            record, [], None, [], participants, grain, segment_id, abc_ctx,
            currents=currents,
        )
        _axes_beat_check(
            record, [], None, participants, grain, segment_id,
            axes_ctx, finalize=True,
        )
        return record
    paths = record.get("paths")
    require_list(paths, "%s.paths" % what, code="beat_record_invalid")
    first, results_by_path = _finalize_path_group(
        paths, participants, grain, currents, segment_id, abc_ctx=abc_ctx)
    expected_id = paths[first]["path_id"] if first is not None else None
    if "adopted_path_id" in record:
        filed_id = record["adopted_path_id"]
        if first is None:
            if filed_id is not None:
                raise EngineError(
                    "beat_record_invalid",
                    "grain %s adopted_path_id must be null when every "
                    "path fails" % grain,
                )
        elif filed_id != expected_id:
            raise EngineError(
                "beat_record_invalid",
                "grain %s adopted_path_id does not name the first "
                "passing path" % grain,
            )
    record["adopted_path_id"] = expected_id
    _finalize_extent_descent(
        record, paths, first, results_by_path, participants, grain,
        segment_id, progression_bands
    )
    _finalize_abc_landing(
        record, paths, first, results_by_path, participants, grain,
        segment_id, abc_ctx, currents=currents
    )
    _axes_beat_check(
        record, paths, first, participants, grain, segment_id,
        axes_ctx, finalize=True, currents=currents, abc_ctx=abc_ctx,
    )
    return record

def _apply_axis_s_contest(record, s_entries, adopted, participants, grain,
                      segment_id, ctx, finalize, currents, abc_ctx):
    """Axis-S paving contest: state per actor starts below S1;
    the filed s_rung is the mechanism's reachable cap, s_ceiling
    the hard top. The beat's single contest per actor decides:
    the protagonist win holds the current S rung, the actor's win advances one. The
    stamped s_rung is the landed rung (absent at S0); from_s/to_s
    join the actor's contest row. Verify recomputes p/roll from
    the stamped inputs and the state transition."""
    state = _contest_state(abc_ctx)
    rows = record.get("contest")
    if not isinstance(rows, list):
        rows = []
        record["contest"] = rows
    by_actor = {
        str(row["actor"]): row for row in rows
        if isinstance(row, dict) and row.get("actor")
    }
    ceilings = ctx.get("s_ceilings") or {}
    out = []
    if finalize:
        for s_actor, declared in s_entries:
            key = "%s|S" % s_actor
            from_s = state.get(key, 0)
            ceiling = ceilings.get(s_actor, ceilings.get("*"))
            cap = declared if ceiling is None else min(declared, ceiling)
            row = by_actor.get(s_actor)
            if row is None:
                inputs = _contest_inputs(
                    currents, participants[0], s_actor,
                    (adopted or {}).get("scores"),
                )
                p, roll, protagonist_won = _contest_outcome(
                    segment_id, grain, s_actor, inputs)
                row = {
                    "actor": s_actor, "inputs": inputs, "p": p,
                    "roll": roll, "protagonist_won": protagonist_won,
                }
                rows.append(row)
                by_actor[s_actor] = row
            protagonist_won = row["protagonist_won"]
            if cap < from_s:
                to_s = from_s
                landed_s = cap
            else:
                attempt = min(from_s + 1, cap)
                landed_s = from_s if protagonist_won else attempt
                to_s = landed_s
            state[key] = to_s
            row["from_s"] = from_s
            row["to_s"] = to_s
            if landed_s > 0:
                out.append((s_actor, landed_s))
        if out:
            if isinstance(record.get("s_rung"), list):
                record["s_rung"] = [
                    {"actor": a, "rung": "S%s" % r} for a, r in out
                ]
            else:
                record["s_rung"] = {
                    "actor": out[0][0], "rung": "S%s" % out[0][1],
                }
        else:
            record.pop("s_rung", None)
        return out
    # validate mirror
    filed = dict(s_entries)
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or "from_s" not in row:
            continue
        s_actor = str(row.get("actor"))
        seen.add(s_actor)
        key = "%s|S" % s_actor
        from_s = state.get(key, 0)
        if row.get("from_s") != from_s:
            raise EngineError(
                "axis_rung_invalid",
                "grain %s contest from_s %r does not match paving "
                "state %s for %s" % (grain, row.get("from_s"), from_s, s_actor),
            )
        inputs = row.get("inputs") or {}
        p, roll, protagonist_won = _contest_outcome(
            segment_id, grain, s_actor, inputs)
        if (row.get("p"), row.get("roll"), row.get("protagonist_won")) != (p, roll, protagonist_won):
            raise EngineError(
                "axis_rung_invalid",
                "grain %s contest p/roll/protagonist_won does not match the "
                "recomputed contest for %s" % (grain, s_actor),
            )
        to_s = row.get("to_s")
        ceiling = ceilings.get(s_actor, ceilings.get("*"))
        if protagonist_won and to_s != from_s:
            raise EngineError(
                "axis_rung_invalid",
                "grain %s the protagonist won the contest but %s advanced "
                "S%s->S%s" % (grain, s_actor, from_s, to_s),
            )
        if not protagonist_won and not (
            from_s <= to_s <= from_s + 1
            and (ceiling is None or to_s <= ceiling)
        ):
            raise EngineError(
                "axis_rung_invalid",
                "grain %s %s S transition %s->%s is not one paving "
                "step under the ceiling" % (grain, s_actor, from_s, to_s),
            )
        state[key] = to_s
        landed_s = filed.get(s_actor)
        if to_s == 0:
            if landed_s is not None:
                raise EngineError(
                    "axis_rung_invalid",
                    "grain %s %s held at S0 but files s_rung S%s"
                    % (grain, s_actor, landed_s),
                )
        elif landed_s != to_s and not (
            landed_s is not None and landed_s < from_s and to_s == from_s
        ):
            raise EngineError(
                "axis_rung_invalid",
                "grain %s %s s_rung %r does not match contest to_s %s"
                % (grain, s_actor, landed_s, to_s),
            )
        if landed_s:
            out.append((s_actor, landed_s))
    for s_actor, _rung in s_entries:
        if s_actor not in seen:
            raise EngineError(
                "axis_rung_invalid",
                "grain %s contest segment files s_rung for %s with "
                "no contest row" % (grain, s_actor),
            )
    return out


def _axes_beat_check(record, paths, first, participants, grain,
                        segment_id, ctx, finalize, currents=None,
                        abc_ctx=None):
    """Axis-S/Z landing gate for one beat record.

    `s_rung` / `z_rung` on the record are the beat's S/Z landings
    (filed as "S5"/"Z2" or {actor, rung}; finalized records store
    the normalized {actor, rung} form). Checks, when the relevant
    context is supplied: direction ceiling per actor, stage gates
    for configured actors, the table A2 cap (above it needs A1),
    exclusive-rung incompatibility with same-beat deep/internal
    landings, pool landing cap, no ABC landing beside a dormant
    landing (one caliber per beat), and the program wake die,
    stamped at certification and recomputed at validation. Returns
    the grain the protagonist woke at, or None.
    """
    ctx = ctx if isinstance(ctx, dict) else {}
    s_raw = record.get("s_rung")
    z_raw = record.get("z_rung")
    # A contest row carrying from_s/to_s with no s_rung is
    # the held-at-S0 form; it still validates below.
    _s_contest_rows = [
        row for row in (record.get("contest") or [])
        if isinstance(row, dict) and "from_s" in row
    ] if _contest_active(abc_ctx) else []
    if s_raw is None and z_raw is None and not _s_contest_rows:
        if record.get("wake_roll") is not None or record.get("woke_at_beat") is not None:
            raise EngineError(
                "axis_rung_invalid",
                "grain %s carries wake stamps but no z_rung landing" % grain,
            )
        # Pool landing cap applies to plain ABC landings too.
        _pool_landing_check(record, grain, ctx)
        return None
    adopted = None
    if first is not None and paths:
        adopted = paths[first]
    else:
        adopted_id = record.get("adopted_path_id")
        for path in paths or []:
            if isinstance(path, dict) and path.get("path_id") == adopted_id:
                adopted = path
                break
    if adopted is None and not _s_contest_rows:
        raise EngineError(
            "axis_rung_invalid",
            "grain %s files an s/z landing but no path was adopted" % grain,
        )
    actor = (
        _extent_main_actor(record, adopted, participants)
        if adopted is not None else None
    )
    if actor is None and _s_contest_rows:
        actor = _s_contest_rows[0].get("actor")
    if actor is None:
        raise EngineError(
            "axis_rung_invalid",
            "grain %s s/z landing main actor cannot be determined" % grain,
        )
    landed_rows = _landed_rows_of(record)
    landed = landed_rows[0] if landed_rows else None
    # s_rung may be a per-actor list (several diced actors
    # land S rungs in one beat); a scalar/dict is the legacy
    # main-actor form and stays stored as a dict.
    s_entries = []
    if s_raw is not None:
        raw_list = s_raw if isinstance(s_raw, list) else [s_raw]
        seen_s_actors = set()
        for item in raw_list:
            s_actor = item.get("actor") if isinstance(item, dict) else None
            if s_actor is None:
                s_actor = actor
            s_actor = str(s_actor)
            if s_actor not in participants:
                raise EngineError(
                    "axis_rung_invalid",
                    "grain %s s_rung actor %s is not a participant"
                    % (grain, s_actor),
                )
            if s_actor in seen_s_actors:
                raise EngineError(
                    "axis_rung_invalid",
                    "grain %s s_rung duplicates actor %s" % (grain, s_actor),
                )
            seen_s_actors.add(s_actor)
            s_entries.append(
                (s_actor, ss_mod.parse_rung(item, "S", ss_mod.axis_s_max(ctx.get("axis_s_table")) or 999, "s_rung"))
            )
        if finalize:
            if isinstance(s_raw, list):
                record["s_rung"] = [
                    {"actor": a, "rung": "S%s" % r} for a, r in s_entries
                ]
            else:
                record["s_rung"] = {
                    "actor": s_entries[0][0],
                    "rung": "S%s" % s_entries[0][1],
                }
    s_rung = s_entries[0][1] if s_entries else None
    z_rung = None
    if z_raw is not None:
        if isinstance(z_raw, dict) and z_raw.get("actor") not in (None, actor):
            raise EngineError(
                "axis_rung_invalid",
                "grain %s z_rung actor %s is not the main actor %s"
                % (grain, z_raw.get("actor"), actor),
            )
        z_rung = ss_mod.parse_rung(z_raw, "Z", ss_mod.axis_z_max(ctx.get("axis_z_table")) or 999, "z_rung")
        if finalize:
            record["z_rung"] = {"actor": actor, "rung": "Z%s" % z_rung}
    if ctx.get("direction_present"):
        checks = [("s", a, r, ctx.get("s_ceilings")) for a, r in s_entries]
        if z_rung is not None:
            checks.append(("z", actor, z_rung, ctx.get("z_ceilings")))
        for axis, check_actor, rung, ceilings in checks:
            ceilings = ceilings or {}
            ceiling = ceilings.get(check_actor, ceilings.get("*"))
            if ceiling is None:
                raise EngineError(
                    "axes_ceiling_missing",
                    "grain %s %s_rung landing for %s but the direction "
                    "declares no %s_ceiling for the actor"
                    % (grain, axis, check_actor, axis),
                )
            if rung > ceiling:
                raise EngineError(
                    "axes_ceiling_exceeded",
                    "grain %s %s_rung %s%s exceeds direction %s_ceiling %s%s"
                    % (grain, axis, axis.upper(), rung, axis, axis.upper(), ceiling),
                )
    if _contest_active(abc_ctx) and (s_entries or _s_contest_rows):
        s_entries = _apply_axis_s_contest(
            record, s_entries, adopted, participants, grain,
            segment_id, ctx, finalize, currents, abc_ctx,
        )
        s_rung = s_entries[0][1] if s_entries else None
    for s_actor, s_value in s_entries:
        ss_mod.check_stage_gate(
            ctx.get("axis_s_table"), s_actor, s_value,
            (ctx.get("obedience") or {}).get(s_actor),
        )
        a = record.get("abc_a")
        if s_value > ss_mod.axis_s_a2_max(ctx.get("axis_s_table")) and a != "A1":
            if a in ("A2", "A3") or ctx.get("require_a"):
                raise EngineError(
                    "axis_s_a2_cap_exceeded",
                    "grain %s s_rung S%s exceeds the A2 cap S%s in %s "
                    "(above the cap needs A1)"
                    % (grain, s_value, ss_mod.axis_s_a2_max(ctx.get("axis_s_table")), a or "unknown A"),
                )
        if ss_mod.rung_exclusive(ctx.get("axis_s_table"), s_value):
            if z_rung is not None and ss_mod.axis_z_internal(ctx.get("axis_z_table"), z_rung):
                raise EngineError(
                    "axis_compat_conflict",
                    "grain %s exclusive S%s conflicts with "
                    "internal dormant landing Z%s" % (grain, s_value, z_rung),
                )
            # Cross-actor: any actor's same-beat internal deep
            # landing conflicts with an exclusive S rung.
            table = ctx.get("abc_table")
            if table is not None:
                for landed_row in landed_rows:
                    rung_row = abc_mod.rung_of(
                        table, landed_row.get("a"), landed_row.get("b"),
                        landed_row.get("c"),
                    )
                    tags = (rung_row or {}).get("tags") or {}
                    internal = set(config_mod.current().get("internal_channels") or [])
                    if tags.get("contact") == "deep" and internal & set(
                        tags.get("channels") or []
                    ):
                        raise EngineError(
                            "axis_compat_conflict",
                            "grain %s exclusive S%s conflicts with "
                            "same-beat internal deep landing %s"
                            % (grain, s_value, landed_row),
                        )
    if z_rung is not None:
        if any(
            _is_strict_int(row.get("b")) and row["b"] > 0 for row in landed_rows
        ):
            raise EngineError(
                "axes_dual_caliber",
                "grain %s carries both a dormant landing Z%s and an ABC "
                "landing %s; one caliber per beat" % (grain, z_rung, landed_rows),
            )
        if ctx.get("prior_woke_grain") is not None:
            raise EngineError(
                "axis_z_after_wake",
                "grain %s files a dormant landing Z%s after the protagonist woke at "
                "grain %s; remaining beats run under awake rules"
                % (grain, z_rung, ctx["prior_woke_grain"]),
            )
        if segment_id is None:
            raise EngineError(
                "axis_rung_invalid",
                "grain %s carries a dormant landing but no segment id was "
                "supplied, so the wake die cannot be recomputed" % grain,
            )
        expected = ss_mod.wake_roll(
            segment_id, grain, z_rung,
            ss_mod.wake_probability(ctx.get("axis_z_table"), z_rung),
        )
        filed = record.get("wake_roll")
        if finalize:
            if filed is not None and filed != expected:
                raise EngineError(
                    "wake_roll_mismatch",
                    "grain %s filed wake_roll %s does not match the "
                    "program die %s" % (grain, filed, expected),
                )
            record["wake_roll"] = expected
            if expected["woke"]:
                record["woke_at_beat"] = grain
            else:
                record.pop("woke_at_beat", None)
        else:
            if filed != expected:
                raise EngineError(
                    "wake_roll_mismatch",
                    "grain %s wake_roll %s does not match recomputed %s"
                    % (grain, filed, expected),
                )
            want_woke = grain if expected["woke"] else None
            if record.get("woke_at_beat") != want_woke:
                raise EngineError(
                    "wake_roll_mismatch",
                    "grain %s woke_at_beat %r does not match the wake "
                    "die (woke=%s)" % (grain, record.get("woke_at_beat"), expected["woke"]),
                )
        _pool_landing_check(record, grain, ctx)
        return grain if expected["woke"] else None
    if record.get("wake_roll") is not None or record.get("woke_at_beat") is not None:
        raise EngineError(
            "axis_rung_invalid",
            "grain %s carries wake stamps but no z_rung landing" % grain,
        )
    _pool_landing_check(record, grain, ctx)
    return None


def _landed_rows_of(record):
    """Normalized landed list (legacy dict -> [dict], v1.91 list)."""
    landed = (record or {}).get("landed")
    if isinstance(landed, dict):
        return [landed]
    if isinstance(landed, list):
        return [row for row in landed if isinstance(row, dict)]
    return []


def _pool_landing_check(record, grain, ctx):
    """Pool landing cap: a pool segment's ABC landing may not
    exceed the actor's own pool coordinate next rung (per A,
    per actor since v1.91)."""
    ctx = ctx if isinstance(ctx, dict) else {}
    by_actor = ctx.get("pool_next_by_actor")
    legacy_next = ctx.get("pool_next")
    if not by_actor and not legacy_next:
        return
    for landed in _landed_rows_of(record):
        if not _is_strict_int(landed.get("b")) or landed["b"] <= 0:
            continue
        actor = str(landed.get("actor") or "")
        if by_actor:
            next_map = by_actor.get(actor)
            if next_map is None:
                continue
        else:
            if ctx.get("pool_actor") and actor != ctx["pool_actor"]:
                continue
            next_map = legacy_next
        ceiling = next_map.get(landed.get("a"))
        if ceiling is None or ss_mod.coord_exceeds(landed, ceiling):
            raise EngineError(
                "pool_ceiling_exceeded",
                "grain %s landed %s exceeds the pool coordinate next "
                "rung %s" % (grain, landed, ceiling),
            )


def _validate_extent_ladder(value, what):
    """An extent ladder is a non-empty, strictly descending list of
    strict ints in 0..100: the rungs of one mechanism's extent, top
    first. It carries extent only — form lives in the path itself
    (Q38(4) as rewritten 2026-12-10)."""
    if not isinstance(value, list) or not value:
        raise EngineError(
            "beat_record_invalid",
            "%s must be a non-empty list of extent rungs" % what,
        )
    for rung in value:
        if not _is_strict_int(rung) or rung < 0 or rung > 100:
            raise EngineError(
                "beat_record_invalid",
                "%s rungs must be integers 0..100" % what,
            )
    for upper, lower in zip(value, value[1:]):
        if lower >= upper:
            raise EngineError(
                "beat_record_invalid",
                "%s must be strictly descending" % what,
            )
    return list(value)


def _effective_ladder(ladder, floor):
    """Truncate a ladder at the Q40 floor (effective achieved − 20).

    The floor binds only descents within the same class of act: when
    the ladder's own top is already below the floor, the path is a
    lesser act than the proven class and the floor does not apply —
    the ladder stands as filed."""
    if floor is None or ladder[0] < floor:
        return list(ladder)
    return [rung for rung in ladder if rung >= floor]


def _extent_main_actor(beat, path, participants):
    """The actor whose extent the descent prices: the initiator named
    on the protagonist's score row of the adopted path, else the one
    non-protagonist the initiative screening leaves uncovered (the
    beat's main actor), else the sole non-protagonist."""
    protagonist = participants[0]
    scores = path.get("scores")
    if isinstance(scores, dict):
        entry = scores.get(protagonist)
        if isinstance(entry, dict):
            initiator = entry.get("initiator")
            if (
                isinstance(initiator, str)
                and initiator in participants
                and initiator != protagonist
            ):
                return initiator
    screening = beat.get("initiative_screening")
    covered = set()
    if isinstance(screening, list):
        for entry in screening:
            if isinstance(entry, dict) and isinstance(
                entry.get("participant"), str
            ):
                covered.add(entry["participant"])
    unscreened = [pid for pid in participants[1:] if pid not in covered]
    if len(unscreened) == 1:
        return unscreened[0]
    if len(participants) == 2:
        return participants[1]
    return None


def _compute_extent_descent(segment_id, grain, path, results, protagonist, actor, floor):
    """Engine-computed landing extent for an adopted path (Q38(4)).

    Her ledger pass (total ≥ 60) lands the top rung outright. Below
    the pass line the protagonist contests each rung boundary with a program
    draw — the protagonist is the non-passer side, a tie counts as the protagonist loss —
    winning a boundary descends one rung, losing stops the descent.
    The floor truncates the ladder before the walk. Returns
    (landed_extent, extent_descent block)."""
    ladder = _validate_extent_ladder(
        path.get("extent_ladder"),
        "path %s extent_ladder" % path.get("path_id"),
    )
    effective = _effective_ladder(ladder, floor)
    descent = {"duels": [], "floor": floor, "pk_source": PK_SOURCE_ENGINE}
    if results[protagonist]["passed"]:
        return effective[0], descent
    index = 0
    while index < len(effective) - 1:
        context = "extent:%s:%s" % (path["path_id"], index)
        roll_protagonist = draw_pk_roll(
            segment_id, grain, context, protagonist, actor,
            "non_passer", results[protagonist]["die_cap"],
        )
        roll_actor = draw_pk_roll(
            segment_id, grain, context, protagonist, actor,
            "passer", results[actor]["die_cap"],
        )
        protagonist_won = roll_protagonist > roll_actor
        descent["duels"].append(
            {
                "boundary": index,
                "roll_protagonist": roll_protagonist,
                "roll_actor": roll_actor,
                "protagonist_won": protagonist_won,
            }
        )
        if not protagonist_won:
            break
        index += 1
    return effective[index], descent


def _finalize_extent_descent(
    record, paths, first, results_by_path, participants, grain,
    segment_id, progression_bands
):
    """Stamp the engine-computed landed extent onto a finalized beat.

    Only an adopted path carrying an `extent_ladder` produces a
    landing. A filed landed_extent / extent_descent that disagrees
    with the computation is rejected, mirroring the adopted_path_id
    discipline; a landing filed where no ladder exists (or no path
    was adopted) is rejected too."""
    filed_landed = record.get("landed_extent")
    filed_descent = record.get("extent_descent")
    if first is None:
        if filed_landed is not None or filed_descent is not None:
            raise EngineError(
                "beat_record_invalid",
                "grain %s files a landed extent but no path was adopted"
                % grain,
            )
        return
    path = paths[first]
    if path.get("extent_ladder") is None:
        if filed_landed is not None or filed_descent is not None:
            raise EngineError(
                "beat_record_invalid",
                "grain %s files a landed extent but the adopted path "
                "carries no extent ladder" % grain,
            )
        return
    _validate_extent_ladder(
        path["extent_ladder"],
        "grain %s path %s extent_ladder" % (grain, path["path_id"]),
    )
    actor = _extent_main_actor(record, path, participants)
    if actor is None:
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s carries an extent ladder but its main "
            "actor cannot be determined" % (grain, path["path_id"]),
        )
    band = (progression_bands or {}).get(actor)
    floor = band - 20 if _is_strict_int(band) and band > 0 else None
    landed, descent = _compute_extent_descent(
        segment_id, grain, path, results_by_path[first],
        participants[0], actor, floor,
    )
    if filed_landed is not None and filed_landed != landed:
        raise EngineError(
            "beat_record_invalid",
            "grain %s filed landed_extent %s does not match the "
            "engine-computed landing %s" % (grain, filed_landed, landed),
        )
    if filed_descent is not None:
        if (
            not isinstance(filed_descent, dict)
            or filed_descent.get("duels") != descent["duels"]
            or filed_descent.get("floor") != descent["floor"]
            or filed_descent.get("pk_source") != PK_SOURCE_ENGINE
        ):
            raise EngineError(
                "beat_record_invalid",
                "grain %s filed extent_descent does not match the "
                "engine-computed descent" % grain,
            )
    record["landed_extent"] = landed
    record["extent_descent"] = descent


def _validate_extent_descent(beat, paths, participants, grain, currents, segment_id):
    """Verify mirror of the extent descent (Q38(4)).

    Applies only when the adopted path carries an `extent_ladder` —
    records without one (every stock record) are exempt. The mirror
    recomputes the walk from the segment id and the floor stamped in
    the record's own extent_descent block, exactly as the program-PK
    mirror recomputes its draws; a stamped landing that disagrees,
    or a landing stamped where no ladder exists, is rejected."""
    adopted_id = beat.get("adopted_path_id")
    adopted = None
    if isinstance(adopted_id, str):
        for path in paths:
            if isinstance(path, dict) and path.get("path_id") == adopted_id:
                adopted = path
                break
    filed_landed = beat.get("landed_extent")
    filed_descent = beat.get("extent_descent")
    if adopted is None or adopted.get("extent_ladder") is None:
        if filed_landed is not None or filed_descent is not None:
            raise EngineError(
                "beat_record_invalid",
                "grain %s carries a landed extent but the adopted "
                "path carries no extent ladder" % grain,
            )
        return
    if segment_id is None:
        raise EngineError(
            "beat_record_invalid",
            "grain %s carries an extent ladder but no segment id was "
            "supplied, so the descent cannot be recomputed" % grain,
        )
    if not isinstance(filed_descent, dict):
        raise EngineError(
            "beat_record_invalid",
            "grain %s adopted path carries an extent ladder but the "
            "record has no engine extent_descent block" % grain,
        )
    floor = filed_descent.get("floor")
    if floor is not None and not _is_strict_int(floor):
        raise EngineError(
            "beat_record_invalid",
            "grain %s extent_descent.floor must be an integer or null"
            % grain,
        )
    actor = _extent_main_actor(beat, adopted, participants)
    if actor is None:
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s carries an extent ladder but its main "
            "actor cannot be determined" % (grain, adopted_id),
        )
    results = _validate_scores(
        adopted, participants, grain, adopted_id, currents
    )
    landed, descent = _compute_extent_descent(
        segment_id, grain, adopted, results, participants[0], actor, floor
    )
    if filed_landed != landed:
        raise EngineError(
            "beat_record_invalid",
            "grain %s landed_extent %s does not match the recomputed "
            "landing %s" % (grain, filed_landed, landed),
        )
    if (
        filed_descent.get("duels") != descent["duels"]
        or filed_descent.get("floor") != descent["floor"]
        or filed_descent.get("pk_source") != PK_SOURCE_ENGINE
    ):
        raise EngineError(
            "beat_record_invalid",
            "grain %s extent_descent does not match the recomputed "
            "descent" % grain,
        )


def _abc_stamp_a(record, participants, abc_ctx):
    """Compute and stamp the beat's A class from its presence filing.

    Returns the A key or None when the beat carries no presence
    declaration (legacy form) or no table context was supplied.
    A filed abc_a that disagrees with the computation is rejected
    (abc_a_mismatch) — A is a program conclusion, never filed.
    """
    if not abc_ctx or not abc_ctx.get("table"):
        return None
    presence = record.get("presence")
    if presence is None:
        if record.get("abc_a") is not None or record.get("landed") is not None:
            raise EngineError(
                "abc_a_mismatch",
                "beat carries abc stamps but no presence declaration",
            )
        return None
    normalized = abc_mod.validate_presence(
        presence, participants, abc_ctx.get("light_range")
    )
    record["presence"] = normalized
    a, outsiders = abc_mod.compute_a(
        normalized["present"],
        normalized["light_count"],
        normalized["door"],
        abc_ctx.get("insiders") or [],
        protagonist=participants[0],
    )
    filed = record.get("abc_a")
    if filed is not None and filed != a:
        raise EngineError(
            "abc_a_mismatch",
            "filed abc_a %s does not match computed %s "
            "(outsiders=%s)" % (filed, a, outsiders),
        )
    record["abc_a"] = a
    record["abc_outsiders"] = outsiders
    return a


def _compute_abc_descent(segment_id, grain, path, results, protagonist,
                         actor, reachable_c, floor_c, context_actor=None):
    """C-rung descent mirroring the extent ladder walk (v1.87).

    Her pass lands reachable_c outright; below the pass line each
    C boundary is contested with a program draw, the protagonist win descends
    one rung. The floor is the actor's achieved C in the same cell
    (proven route), truncated like the extent floor.
    """
    descent = {"duels": [], "floor_c": floor_c, "pk_source": PK_SOURCE_ENGINE}
    if results[protagonist]["passed"]:
        return reachable_c, descent
    low = 0
    if floor_c is not None and reachable_c >= floor_c:
        low = min(floor_c, reachable_c)
    index = reachable_c
    boundary = 0
    while index > low:
        if context_actor is None:
            context = "abc:%s:%s" % (path["path_id"], boundary)
        else:
            context = "abc:%s:%s:%s" % (path["path_id"], context_actor, boundary)
        roll_protagonist = draw_pk_roll(
            segment_id, grain, context, protagonist, actor,
            "non_passer", results[protagonist]["die_cap"],
        )
        roll_actor = draw_pk_roll(
            segment_id, grain, context, protagonist, actor,
            "passer", results[actor]["die_cap"],
        )
        protagonist_won = roll_protagonist > roll_actor
        descent["duels"].append(
            {
                "boundary": boundary,
                "from_c": index,
                "roll_protagonist": roll_protagonist,
                "roll_actor": roll_actor,
                "protagonist_won": protagonist_won,
            }
        )
        if not protagonist_won:
            break
        index -= 1
        boundary += 1
    return index, descent


def _abc_path_declaration(path, table, a, grain):
    """(target_b, reachable_c) from a path, or (None, None) legacy."""
    target_b = path.get("target_b")
    reachable_c = path.get("reachable_c")
    if target_b is None and reachable_c is None:
        return None, None
    if not _is_strict_int(target_b) or abc_mod.cell_of(table, a, target_b) is None:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s path %s target_b %r is not a cell of %s"
            % (grain, path.get("path_id"), target_b, a),
        )
    if abc_mod.rung_of(table, a, target_b, reachable_c) is None:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s path %s reachable_c %r outside %s-B%s ladder"
            % (grain, path.get("path_id"), reachable_c, a, target_b),
        )
    return target_b, reachable_c


def physical_channels():
    """Single-occupancy channels for multi-participant arbitration."""
    return frozenset(config_mod.current().get("physical_channels") or [])



def _witnesses_of(item, actor, participants, grain):
    """Filed witnesses of one landing.

    witnesses: filed participants who actually perceived this
    landing this beat. Default is nobody: co-diced executors do
    not automatically know each other's escalated behavior.
    """
    raw = item.get("witnesses")
    if raw is None:
        return []
    require_list(raw, "grain %s witnesses" % grain,
                 code="shared_knowledge_invalid")
    out = []
    for w in raw:
        if not isinstance(w, str) or w not in participants:
            raise EngineError(
                "shared_knowledge_invalid",
                "grain %s witness %r is not a filed participant"
                % (grain, w),
            )
        if w == actor or w == participants[0]:
            raise EngineError(
                "shared_knowledge_invalid",
                "grain %s witness %s is the actor or the protagonist"
                % (grain, w),
            )
        if w not in out:
            out.append(w)
    return out


def shared_knowledge_pairs(record, table=None):
    """Directed (knower, actor) pairs one beat record proves.

    Basis (v1.92): a filed witness of a landing knows that actor's
    behavior; actors co-landing on a multi-actor rung
    (min_actors >= 2) know each other; an accepted invitation
    makes inviter and invitee mutually aware. Same-beat landings
    on single-actor rungs prove nothing by themselves.
    """
    pairs = set()
    landed = record.get("landed")
    rows = landed if isinstance(landed, list) else (
        [landed] if isinstance(landed, dict) else [])
    actors = []
    multi = False
    for row in rows:
        if not isinstance(row, dict) or not row.get("actor"):
            continue
        actor = str(row["actor"])
        actors.append(actor)
        for w in row.get("witnesses") or []:
            pairs.add((str(w), actor))
        if table is not None:
            rung = abc_mod.rung_of(table, row.get("a"), row.get("b"),
                                   row.get("c"))
            if ((rung or {}).get("tags") or {}).get("min_actors", 1) >= 2:
                multi = True
    if multi:
        for x in actors:
            for y in actors:
                if x != y:
                    pairs.add((x, y))
    for item in record.get("invitations") or []:
        if isinstance(item, dict) and item.get("accepted"):
            seat, inviter = item.get("seat"), item.get("inviter")
            if seat and inviter:
                pairs.add((str(seat), str(inviter)))
                pairs.add((str(inviter), str(seat)))
    return pairs


def _check_shared_knowledge_claims(record, grain, abc_ctx):
    """Validate filed shared_knowledge claims against proven pairs.

    A claim {knower, actor} asserts knower's cabin/entry may cite
    actor's escalated behavior. It is legal only with a witness /
    co-landing / invitation basis in this segment up to this beat.
    """
    table = (abc_ctx or {}).get("table")
    proven = set((abc_ctx or {}).get("shared_knowledge") or set())
    proven |= shared_knowledge_pairs(record, table)
    if isinstance(abc_ctx, dict):
        abc_ctx["shared_knowledge"] = proven
    raw = record.get("shared_knowledge")
    if raw is None:
        return
    require_list(raw, "grain %s shared_knowledge" % grain,
                 code="shared_knowledge_invalid")
    for item in raw:
        require_object(item, "grain %s shared_knowledge entry" % grain,
                       code="shared_knowledge_invalid")
        knower, actor = item.get("knower"), item.get("actor")
        if (knower, actor) not in proven:
            raise EngineError(
                "shared_knowledge_unproven",
                "grain %s claim %s knows %s's escalated behavior has no "
                "witness/co-landing/invitation basis; co-diced "
                "executors are mutually unaware by default"
                % (grain, knower, actor),
            )


def _actor_landing_declarations(path, table, a, grain, main_actor, participants):
    """Co-actor landing declarations from the adopted path.

    actor_landings: [{actor, target_b, reachable_c}] — one per
    additional diced actor (v1.91). The main actor declares through
    the path's own target_b/reachable_c.
    """
    raw = path.get("actor_landings")
    if raw is None:
        return []
    require_list(raw, "grain %s actor_landings" % grain, code="abc_coordinate_invalid")
    if len(raw) > 3:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s actor_landings has %s entries; at most 4 actors "
            "land in one beat" % (grain, len(raw) + 1),
        )
    out = []
    seen = {main_actor}
    for item in raw:
        require_object(
            item, "grain %s actor_landings entry" % grain,
            code="abc_coordinate_invalid",
        )
        actor = item.get("actor")
        if not isinstance(actor, str) or actor not in participants:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s actor_landings actor %r is not a participant"
                % (grain, actor),
            )
        if actor in seen:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s actor_landings duplicates actor %s" % (grain, actor),
            )
        seen.add(actor)
        target_b, reachable_c = _abc_path_declaration(item, table, a, grain)
        if target_b is None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s actor_landings for %s declares no "
                "target_b/reachable_c" % (grain, actor),
            )
        out.append((actor, target_b, reachable_c,
                    _witnesses_of(item, actor, participants, grain)))
    return out


def _descent_margin(descent):
    """PK margin for channel arbitration: the protagonist pass (no duels) is
    the strongest; otherwise the summed roll difference. Contest
    segments carry the contest margin directly."""
    if descent.get("contest"):
        return descent.get("margin") or 0.0
    duels = descent.get("duels") or []
    if not duels:
        return 10.0
    return sum(
        (duel.get("roll_actor") or 0) - (duel.get("roll_protagonist") or 0)
        for duel in duels
    )


def _compute_landings(record, path, results, participants, grain,
                      segment_id, abc_ctx, a, floor_overrides=None,
                      invite_decls=None, group_decls=None,
                      currents=None, contest_inputs_override=None):
    """Program landings for one adopted path (v1.87 + v1.91).

    Returns (landed_rows, descents_by_actor, arbitration,
    contests_by_actor) or None. In a contest segment (v1.99) each
    declaration runs the paving state machine instead of the
    descent: state per (actor, A, B) starts below C1 (c=0) each
    segment, one contest per actor per beat, the protagonist win holds the
    current rung, the actor's win advances one rung toward
    min(state+1, reachable_c, cell top); reachable_c below the
    state lands reachable_c and the state does not retreat.
    when the path declares no abc target (legacy form). Main actor
    first, then actor_landings co-actors in declaration order.
    Each actor descends the actor's own C ladder; physical-channel
    conflicts arbitrate by PK margin, the loser descending to the
    highest reachable rung not using an occupied channel.
    floor_overrides ({actor: floor_c}) is the verify mirror's
    frozen-floor input.
    """
    table = abc_ctx["table"]
    # v1.95 actor_groups: group_decls = [(actor, adopted_path,
    # results)] — each co-present diced actor's own adopted path
    # declares the actor's landing; no main path carries co-actors as
    # actor_landings appendages. Results are per-actor (the actor's own
    # path's score rows), descent draws keyed by actor.
    results_by_actor = {}
    if group_decls is not None:
        declarations = []
        for actor, gpath, gresults in group_decls:
            if gpath.get("actor_landings"):
                raise EngineError(
                    "abc_coordinate_invalid",
                    "grain %s actor_group %s path carries actor_landings; "
                    "co-actors land through their own group"
                    % (grain, actor),
                )
            target_b, reachable_c = _abc_path_declaration(
                gpath, table, a, grain)
            if target_b is None:
                continue
            declarations.append(
                (actor, target_b, reachable_c,
                 _witnesses_of(gpath, actor, participants, grain)))
            results_by_actor[actor] = (gpath, gresults)
        if not declarations:
            return None
        path = group_decls[0][1]
    else:
        target_b, reachable_c = _abc_path_declaration(path, table, a, grain)
        if target_b is None:
            if path.get("actor_landings"):
                raise EngineError(
                    "abc_coordinate_invalid",
                    "grain %s path %s carries actor_landings but declares "
                    "no target_b/reachable_c" % (grain, path.get("path_id")),
                )
            return None
        main_actor = _extent_main_actor(record, path, participants)
        if main_actor is None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s path %s carries an abc declaration but its main "
                "actor cannot be determined" % (grain, path.get("path_id")),
            )
        declarations = [(main_actor, target_b, reachable_c,
                         _witnesses_of(path, main_actor, participants, grain))]
        declarations.extend(
            _actor_landing_declarations(path, table, a, grain, main_actor, participants)
        )
    escalated_actors = abc_ctx.get("escalated_actors") or []
    ceilings = abc_ctx.get("actor_ceilings") or {}
    invite_decls = invite_decls or []
    n_actors = max(len(declarations), len(escalated_actors)) + len(invite_decls)
    landed_rows = []
    descents = {}
    contests = {}
    contest = _contest_active(abc_ctx)
    state = _contest_state(abc_ctx) if contest else {}
    for index, (actor, decl_b, decl_c, witnesses) in enumerate(declarations):
        if escalated_actors and actor not in escalated_actors:
            raise EngineError(
                "abc_actor_not_diced",
                "grain %s landing actor %s is not in the diced/task "
                "actor set %s" % (grain, actor, escalated_actors),
            )
        ceiling = (ceilings.get(actor) or {}).get(a)
        if ceiling is not None and decl_b > ceiling:
            raise EngineError(
                "abc_ceiling_exceeded",
                "grain %s %s target_b B%s exceeds the actor's direction "
                "ceiling B%s in %s" % (grain, actor, decl_b, ceiling, a),
            )
        if floor_overrides is not None and actor in floor_overrides:
            floor_c = floor_overrides[actor]
        else:
            coords = (abc_ctx.get("coordinates") or {}).get(actor) or {}
            achieved = coords.get(a) or {}
            floor_c = None
            if achieved.get("b") == decl_b and _is_strict_int(achieved.get("c")):
                floor_c = achieved["c"]
        actor_path, actor_results = results_by_actor.get(
            actor, (path, results))
        if contest:
            inputs = (contest_inputs_override or {}).get(actor) or (
                _contest_inputs(
                    currents, participants[0], actor,
                    actor_path.get("scores"),
                )
            )
            p, roll, protagonist_won = _contest_outcome(
                segment_id, grain, actor, inputs)
            key = "%s|%s|%s" % (actor, a, decl_b)
            from_c = state.get(key, 0)
            if decl_c < from_c:
                landed_c = decl_c
                to_c = from_c
            else:
                attempt = min(from_c + 1, decl_c,
                              abc_mod.top_c(table, a, decl_b))
                landed_c = from_c if protagonist_won else attempt
                to_c = landed_c
            state[key] = to_c
            contests[actor] = {
                "actor": actor,
                "inputs": inputs,
                "p": p,
                "roll": roll,
                "protagonist_won": protagonist_won,
                "from_c": from_c,
                "to_c": to_c,
            }
            descent = {"contest": True, "margin": (roll - p * 100) / 100.0}
        else:
            landed_c, descent = _compute_abc_descent(
                segment_id, grain, actor_path, actor_results,
                participants[0], actor,
                decl_c, floor_c,
                context_actor=(
                    actor if group_decls is not None
                    else (None if index == 0 else actor)),
            )
        rung = abc_mod.rung_of(table, a, decl_b, landed_c)
        min_actors = (rung or {}).get("tags", {}).get("min_actors", 1)
        if min_actors > n_actors:
            raise EngineError(
                "abc_min_actors",
                "grain %s %s landed %s-B%s-C%s needs %s actors; this "
                "segment has %s" % (grain, actor, a, decl_b, landed_c,
                                    min_actors, n_actors),
            )
        row = {"actor": actor, "a": a, "b": decl_b, "c": landed_c}
        if witnesses:
            row["witnesses"] = witnesses
        landed_rows.append(row)
        descents[actor] = descent
    # Invited joiners land at their declared rung: the protagonist has no
    # refusal over invited participation, so no descent is drawn.
    for decl in invite_decls:
        rung = abc_mod.rung_of(table, a, decl["target_b"], decl["reachable_c"])
        min_actors = (rung or {}).get("tags", {}).get("min_actors", 1)
        if min_actors > n_actors:
            raise EngineError(
                "abc_min_actors",
                "grain %s invited %s landed %s-B%s-C%s needs %s "
                "actors; this beat has %s"
                % (grain, decl["actor"], a, decl["target_b"],
                   decl["reachable_c"], min_actors, n_actors),
            )
        row = {"actor": decl["actor"], "a": a,
               "b": decl["target_b"], "c": decl["reachable_c"]}
        if decl.get("light"):
            row["light"] = True
        if decl.get("witnesses"):
            row["witnesses"] = decl["witnesses"]
        landed_rows.append(row)
        descents[decl["actor"]] = {"duels": [], "floor_c": None,
                                   "pk_source": PK_SOURCE_ENGINE,
                                   "invite": True}
    if len(landed_rows) > INVITE_MAX_ACTORS:
        raise EngineError(
            "invite_cap_exceeded",
            "grain %s lands %s actors; at most %s"
            % (grain, len(landed_rows), INVITE_MAX_ACTORS),
        )
    # Channel arbitration across actors.
    arbitration = []
    if len(landed_rows) > 1:
        def _margin(i):
            descent = descents[landed_rows[i]["actor"]]
            if descent.get("invite"):
                return -1.0
            return _descent_margin(descent)

        order = sorted(
            range(len(landed_rows)),
            key=lambda i: (-_margin(i), i),
        )
        occupied = {}
        for i in order:
            row = landed_rows[i]
            rung = abc_mod.rung_of(table, a, row["b"], row["c"])
            channels = physical_channels() & set(
                (rung or {}).get("tags", {}).get("channels") or []
            )
            conflict = channels & set(occupied)
            if not conflict:
                for channel in channels:
                    occupied[channel] = row["actor"]
                continue
            # Descend to the highest rung not using an occupied
            # channel (same B first, then lower B), min_actors held.
            placed = None
            for b in range(row["b"], -1, -1):
                top = row["c"] if b == row["b"] else abc_mod.top_c(table, a, b)
                for c in range(top, -1, -1):
                    cand = abc_mod.rung_of(table, a, b, c)
                    tags = (cand or {}).get("tags") or {}
                    cand_channels = physical_channels() & set(tags.get("channels") or [])
                    if cand_channels & set(occupied):
                        continue
                    if tags.get("min_actors", 1) > n_actors:
                        continue
                    placed = (b, c, cand_channels)
                    break
                if placed is not None:
                    break
            if placed is None:  # B0-C0 always qualifies; defensive
                placed = (0, 0, frozenset())
            arbitration.append(
                {
                    "actor": row["actor"],
                    "channels": sorted(conflict),
                    "held_by": sorted({occupied[ch] for ch in conflict}),
                    "from": {"a": a, "b": row["b"], "c": row["c"]},
                    "to": {"a": a, "b": placed[0], "c": placed[1]},
                    "margin": _margin(i),
                }
            )
            row["b"], row["c"] = placed[0], placed[1]
            for channel in placed[2]:
                occupied[channel] = row["actor"]
    return landed_rows, descents, arbitration, contests


def _landed_storage_form(landed_rows, abc_ctx):
    """List form for segments with an escalated source (v1.91); the
    legacy single dict for segments without one."""
    if abc_ctx.get("escalated_actors") or len(landed_rows) > 1:
        out = []
        for row in landed_rows:
            stored = {"actor": row["actor"], "a": row["a"],
                      "b": row["b"], "c": row["c"]}
            if row.get("light"):
                stored["light"] = True
            if row.get("witnesses"):
                stored["witnesses"] = list(row["witnesses"])
            out.append(stored)
        return out
    row = landed_rows[0]
    stored = {"a": row["a"], "b": row["b"], "c": row["c"],
              "actor": row["actor"]}
    if row.get("witnesses"):
        stored["witnesses"] = list(row["witnesses"])
    return stored


def _descent_storage_form(descents, landed_rows, abc_ctx=None):
    """Per-actor descent dict whenever the segment has an escalated
    source (mirroring _landed_storage_form's list form); the bare
    single-descent form is legacy single-actor only. Collapsing a
    multi-actor segment's single landing to the bare form loses
    the actor attribution the verify mirror needs to freeze that
    actor's floor (D25-T2 grain 2)."""
    if (
        len(landed_rows) == 1
        and not descents[landed_rows[0]["actor"]].get("invite")
        and not (abc_ctx or {}).get("escalated_actors")
    ):
        return descents[landed_rows[0]["actor"]]
    return descents



# Light-participant invitation channel: an undiced person present
# joins only when a diced executor invites them and they accept.
# Only the invitee may refuse, by the program acceptance die per
# contact tier. Landing geometry is pack data
# (config.invite_landing_b: {A: B or [B, ...]}); axis beats do not
# open the channel. Invited joiners count toward the actor cap.
INVITE_RATES = {"touch": 0.5, "deep": 0.35, "intimate": 0.25}
INVITE_MAX_ACTORS = 4


def invite_roll(segment_id, grain, seat):
    seed = "cabin-invite-v1|%s|%s|%s" % (segment_id, grain, seat)
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def _invite_state(abc_ctx):
    state = abc_ctx.get("invite_state")
    if not isinstance(state, dict):
        state = {"refused": set(), "accepted": set()}
        abc_ctx["invite_state"] = state
    return state


def _process_invitations(record, participants, grain, segment_id, abc_ctx, a):
    """Validate/stamp beat invitations; return accepted declarations.

    Each filed invitation: {seat, inviter, tier, perceived,
    target_b, reachable_c}. The program stamps roll/accepted
    (deterministic, verify recomputes). A refused seat is not
    invited again this segment. Accepted declarations carry the
    landing coordinate for _compute_landings.
    """
    raw = record.get("invitations")
    if raw is None:
        return []
    require_list(raw, "grain %s invitations" % grain, code="invite_invalid")
    if not raw:
        return []
    if segment_id is None:
        raise EngineError(
            "invite_invalid",
            "grain %s carries invitations but no segment id was "
            "supplied, so the acceptance die cannot be recomputed" % grain,
        )
    if record.get("s_rung") is not None or record.get("z_rung") is not None:
        raise EngineError(
            "invite_invalid",
            "grain %s: axis beats do not open the invitation "
            "channel" % grain,
        )
    if a not in ("A2", "A3"):
        raise EngineError(
            "invite_invalid",
            "grain %s: invitations open only in A2/A3, not %s" % (grain, a),
        )
    table = abc_ctx["table"]
    escalated_actors = [str(x) for x in (abc_ctx.get("escalated_actors") or [])]
    state = _invite_state(abc_ctx)
    accepted = []
    seen = set()
    for i, item in enumerate(raw):
        what = "grain %s invitations[%s]" % (grain, i)
        require_object(item, what, code="invite_invalid")
        seat = item.get("seat")
        inviter = item.get("inviter")
        tier = item.get("tier")
        if not isinstance(seat, str) or not seat.strip():
            raise EngineError("invite_invalid", "%s.seat is empty" % what)
        if seat == participants[0] or seat in escalated_actors:
            raise EngineError(
                "invite_invalid",
                "%s.seat %s is the protagonist or already a diced "
                "executor" % (what, seat),
            )
        if seat in seen:
            raise EngineError(
                "invite_invalid", "%s duplicates seat %s" % (what, seat)
            )
        seen.add(seat)
        if inviter not in escalated_actors:
            raise EngineError(
                "invite_invalid",
                "%s.inviter %r is not a diced/task executor %s"
                % (what, inviter, escalated_actors),
            )
        if tier not in INVITE_RATES:
            raise EngineError(
                "invite_invalid",
                "%s.tier %r must be touch/deep/intimate"
                % (what, tier),
            )
        if item.get("perceived") != "witnessed":
            raise EngineError(
                "invite_invalid",
                "%s.perceived must be witnessed; only a witness who has "
                "seen the scene can be invited" % what,
            )
        if seat in state["refused"]:
            raise EngineError(
                "invite_refused_seat",
                "grain %s seat %s refused an earlier invitation and "
                "is not invited again this segment" % (grain, seat),
            )
        target_b, reachable_c = _abc_path_declaration(item, table, a, grain)
        if target_b is None:
            raise EngineError(
                "invite_invalid",
                "%s declares no target_b/reachable_c" % what,
            )
        landing = (config_mod.current().get("invite_landing_b") or {}).get(a)
        allowed = landing if isinstance(landing, list) else [landing]
        if landing is not None and target_b not in allowed:
            raise EngineError(
                "invite_invalid",
                "%s %s invitation lands in %s, not B%s"
                % (what, a, "/".join("B%s" % b for b in allowed), target_b),
            )
        rung = abc_mod.rung_of(table, a, target_b, reachable_c)
        tags = (rung or {}).get("tags") or {}
        contact = tags.get("contact")
        if tier == "touch" and contact not in ("touch", "none"):
            raise EngineError(
                "invite_invalid",
                "%s touch-tier invitation cannot land contact=%s"
                % (what, contact),
            )
        if tier == "deep" and tags.get("culminating"):
            raise EngineError(
                "invite_invalid",
                "%s deep-tier invitation cannot land a "
                "culminating rung" % what,
            )
        roll = invite_roll(segment_id, grain, seat)
        is_accepted = roll < INVITE_RATES[tier]
        if "roll" in item and item["roll"] is not None and item["roll"] != roll:
            raise EngineError(
                "invite_roll_mismatch",
                "%s filed roll %r does not match program die %r"
                % (what, item["roll"], roll),
            )
        if "accepted" in item and item["accepted"] is not None \
                and item["accepted"] is not is_accepted:
            raise EngineError(
                "invite_roll_mismatch",
                "%s filed accepted %r does not match program die "
                "(roll %.4f vs rate %.2f)"
                % (what, item["accepted"], roll, INVITE_RATES[tier]),
            )
        item["roll"] = roll
        item["accepted"] = is_accepted
        item["rate"] = INVITE_RATES[tier]
        if is_accepted:
            if seat not in state["accepted"] and \
                    len(escalated_actors) + len(state["accepted"]) + 1 > INVITE_MAX_ACTORS:
                raise EngineError(
                    "invite_cap_exceeded",
                    "grain %s inviting %s would exceed the "
                    "four-actor cap (diced %s + invited %s)"
                    % (grain, seat, escalated_actors, sorted(state["accepted"])),
                )
            state["accepted"].add(seat)
            accepted.append({
                "actor": seat,
                "witnesses": [inviter] if inviter in participants else [],
                "target_b": target_b,
                "reachable_c": reachable_c,
                "light": seat not in participants,
            })
        else:
            state["refused"].add(seat)
    return accepted


def _finalize_abc_landing(record, paths, first, results_by_path,
                          participants, grain, segment_id, abc_ctx,
                          group_decls=None, currents=None):
    """Stamp abc_a + landed coordinates at certification."""
    a = _abc_stamp_a(record, participants, abc_ctx)
    if a is None:
        return
    filed_landed = record.get("landed")
    if first is None:
        _check_shared_knowledge_claims(record, grain, abc_ctx)
        if record.get("invitations"):
            raise EngineError(
                "invite_invalid",
                "grain %s files invitations but no path was adopted" % grain,
            )
        if filed_landed is not None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s files a landed coordinate but no path was adopted"
                % grain,
            )
        return
    path = paths[first]
    invite_decls = _process_invitations(
        record, participants, grain, segment_id, abc_ctx, a
    )
    computed = _compute_landings(
        record, path,
        results_by_path[first] if results_by_path else None,
        participants, grain,
        segment_id, abc_ctx, a, invite_decls=invite_decls,
        group_decls=group_decls, currents=currents,
    )
    if computed is None:
        if filed_landed is not None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s files a landed coordinate but the adopted path "
                "declares no target_b/reachable_c" % grain,
            )
        return
    landed_rows, descents, arbitration, contests = computed
    landed = _landed_storage_form(landed_rows, abc_ctx)
    if filed_landed is not None and filed_landed != landed:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s filed landed %s does not match engine-computed %s"
            % (grain, filed_landed, landed),
        )
    record["landed"] = landed
    if abc_ctx.get("param_version") in CHAN_FAMILY and landed_rows:
        from engine.channels import scene_tension as _st
        from engine.abc import top_c as _top_c
        _vals = []
        for _row in landed_rows:
            if isinstance(_row, dict) and _row.get("a"):
                _vals.append(_st(_row["a"], _row.get("b"), _row.get("c"),
                                 _top_c(abc_ctx["table"], _row["a"], _row.get("b"))))
        if _vals:
            record["scene_tension"] = max(_vals)
    _check_shared_knowledge_claims(record, grain, abc_ctx)
    if _contest_active(abc_ctx):
        # v1.99 stamp form: contest records replace abc_descent.
        record.pop("abc_descent", None)
        record["contest"] = list(contests.values())
    else:
        record["abc_descent"] = _descent_storage_form(
            descents, landed_rows, abc_ctx)
    if arbitration:
        record["channel_arbitration"] = arbitration
    else:
        record.pop("channel_arbitration", None)


def _validate_abc_landing(beat, paths, participants, grain, currents,
                          segment_id, abc_ctx):
    """Verify mirror of the abc stamps (v1.87 + v1.91)."""
    if not abc_ctx or not abc_ctx.get("table"):
        return
    record = copy.deepcopy(beat)
    a = _abc_stamp_a(record, participants, abc_ctx)
    if a is None:
        return
    if beat.get("abc_a") != a:
        raise EngineError(
            "abc_a_mismatch",
            "grain %s abc_a %r does not match recomputed %s"
            % (grain, beat.get("abc_a"), a),
        )
    adopted_id = beat.get("adopted_path_id")
    adopted = None
    for path in paths or []:
        if isinstance(path, dict) and path.get("path_id") == adopted_id:
            adopted = path
            break
    # v1.95 actor_groups mirror: each group's adopted path declares
    # that actor's landing with the actor's own score rows.
    group_decls = None
    groups = _actor_groups_of(beat)
    if groups is not None:
        group_decls = []
        for group in groups:
            gadopted = _group_adopted(group)
            if gadopted is not None:
                group_decls.append((
                    group["actor"], gadopted,
                    _validate_scores(gadopted, participants, grain,
                                     gadopted.get("path_id"), currents),
                ))
        adopted = group_decls[0][1] if group_decls else None
        adopted_id = adopted.get("path_id") if adopted else None
    filed_landed = beat.get("landed")
    if adopted is None:
        if beat.get("invitations"):
            raise EngineError(
                "invite_invalid",
                "grain %s carries invitations but no adopted path" % grain,
            )
        if filed_landed is not None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s carries a landed coordinate but no adopted path"
                % grain,
            )
        return
    table = abc_ctx["table"]
    if group_decls is not None:
        target_b = None
        for _actor, gpath, _res in group_decls:
            tb, _rc = _abc_path_declaration(gpath, table, a, grain)
            if tb is not None:
                target_b = tb
                break
    else:
        target_b, _reachable_c = _abc_path_declaration(adopted, table, a, grain)
    if target_b is None:
        if filed_landed is not None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s carries a landed coordinate but the adopted "
                "path declares none" % grain,
            )
        return
    if segment_id is None:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s carries an abc landing but no segment id was "
            "supplied, so the descent cannot be recomputed" % grain,
        )
    contest = _contest_active(abc_ctx)
    descent = beat.get("abc_descent")
    filed_contest = beat.get("contest")
    if contest:
        if descent is not None:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s contest segment carries legacy abc_descent; "
                "the contest record replaces it" % grain,
            )
        if not isinstance(filed_contest, list) or not filed_contest:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s adopted path declares abc but the record has "
                "no engine contest block" % grain,
            )
        descent = {}
    elif not isinstance(descent, dict):
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s adopted path declares abc but the record has no "
            "engine abc_descent block" % grain,
        )
    # Frozen floors: legacy single descent carries floor_c at top
    # level; the per-actor form carries one descent per actor. The
    # bare form's owner is the single landed row's actor — never
    # the _extent_main_actor heuristic, which cannot name an owner
    # when several diced actors are present but only one landed
    # (actor_groups, D25-T2 grain 2: it returned None, the frozen
    # floor was dropped, and the recompute read the post-settle
    # ratcheted coordinate instead).
    if "duels" in descent:
        filed_rows = _landed_rows_of(beat)
        if len(filed_rows) == 1 and filed_rows[0].get("actor"):
            main_actor = filed_rows[0]["actor"]
        else:
            main_actor = _extent_main_actor(beat, adopted, participants)
        floor_overrides = {main_actor: descent.get("floor_c")}
    else:
        floor_overrides = {
            actor: (block or {}).get("floor_c")
            for actor, block in descent.items()
            if isinstance(block, dict)
        }
    results = _validate_scores(adopted, participants, grain, adopted_id, currents)
    invite_decls = _process_invitations(
        record, participants, grain, segment_id, abc_ctx, a
    )
    # Contest verify recomputes from the stamped inputs, never
    # from live currents.
    contest_override = None
    if contest:
        contest_override = {}
        for row in filed_contest:
            if isinstance(row, dict) and row.get("actor"):
                contest_override[str(row["actor"])] = row.get("inputs") or {}
    landed_rows, descents, arbitration, contests = _compute_landings(
        beat, adopted, results, participants, grain, segment_id,
        abc_ctx, a, floor_overrides=floor_overrides,
        invite_decls=invite_decls, group_decls=group_decls,
        currents=currents, contest_inputs_override=contest_override,
    )
    landed = _landed_storage_form(landed_rows, abc_ctx)
    if filed_landed != landed:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s landed %s does not match recomputed %s"
            % (grain, filed_landed, landed),
        )
    if abc_ctx.get("param_version") in CHAN_FAMILY and landed_rows:
        from engine.channels import scene_tension as _st
        from engine.abc import top_c as _top_c
        _expected = max(
            _st(r["a"], r.get("b"), r.get("c"),
                _top_c(abc_ctx["table"], r["a"], r.get("b")))
            for r in landed_rows if isinstance(r, dict) and r.get("a"))
        if beat.get("scene_tension") != _expected:
            raise EngineError(
                "scene_tension_mismatch",
                "grain %s scene_tension %r != recomputed %s"
                % (grain, beat.get("scene_tension"), _expected))
    _check_shared_knowledge_claims(beat, grain, abc_ctx)
    if contest:
        expected_contest = list(contests.values())
        filed_core = [
            {k: row.get(k) for k in
             ("actor", "inputs", "p", "roll", "protagonist_won", "from_c", "to_c")}
            if isinstance(row, dict) else row
            for row in filed_contest
        ]
        if filed_core != expected_contest:
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s contest does not match the recomputed "
                "contest (stamped inputs, paving state)" % grain,
            )
        if (beat.get("channel_arbitration") or None) != (arbitration or None):
            raise EngineError(
                "abc_coordinate_invalid",
                "grain %s channel_arbitration does not match the "
                "recomputed arbitration" % grain,
            )
        return
    stored_descent = _descent_storage_form(descents, landed_rows, abc_ctx)
    # Legacy bare container (pre-fix stamps in escalated segments):
    # accepted only when its content equals the recomputed descent
    # of the single landed actor — content is still fully checked,
    # only the container shape is grandfathered.
    legacy_bare = (
        "duels" in descent
        and len(landed_rows) == 1
        and descent == descents.get(landed_rows[0]["actor"])
    )
    if descent != stored_descent and not legacy_bare:
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s abc_descent does not match the recomputed descent"
            % grain,
        )
    if (beat.get("channel_arbitration") or None) != (arbitration or None):
        raise EngineError(
            "abc_coordinate_invalid",
            "grain %s channel_arbitration does not match the "
            "recomputed arbitration" % grain,
        )


def _fill_adoption_flag(path, expect, grain, path_id, first, index):
    if "adopted" not in path or path["adopted"] is None:
        path["adopted"] = expect
        return
    value = path["adopted"]
    if type(value) is not bool:
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s adopted and mandatory_goal must be booleans"
            % (grain, path_id),
        )
    if value is not expect:
        if value and first is not None and index > first:
            raise EngineError(
                "beat_record_invalid",
                "grain %s path %s marked adopted after an earlier "
                "passing path" % (grain, path_id),
            )
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s adopted flag does not match the scores "
            "and pk" % (grain, path_id),
        )


def _fill_mandatory_flag(path, expect, grain, path_id):
    if "mandatory_goal" not in path or path["mandatory_goal"] is None:
        path["mandatory_goal"] = expect
        return
    value = path["mandatory_goal"]
    if type(value) is not bool:
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s adopted and mandatory_goal must be booleans"
            % (grain, path_id),
        )
    if value is not expect:
        if expect:
            raise EngineError(
                "beat_record_invalid",
                "grain %s path %s is adopted but mandatory_goal is false"
                % (grain, path_id),
            )
        raise EngineError(
            "beat_record_invalid",
            "grain %s path %s mandatory_goal is set on a path that was "
            "not adopted" % (grain, path_id),
        )


def _finalize_screening(record, participants, grain, declared_options, currents, segment_id, abc_ctx=None):
    screening = record.get("tendency_screening")
    if screening is None:
        return
    require_list(
        screening, "grain %s tendency_screening" % grain, code="beat_record_invalid"
    )
    for i, entry in enumerate(screening):
        what = "grain %s tendency_screening[%s]" % (grain, i)
        require_object(entry, what, code="beat_record_invalid")
        option_id = entry.get("option_id")
        if not isinstance(option_id, str) or option_id not in declared_options:
            raise EngineError(
                "beat_record_invalid",
                "%s names tendency option %s, which the direction did "
                "not declare" % (what, option_id),
            )
        initiator = entry.get("initiator")
        if initiator not in participants:
            raise EngineError(
                "beat_record_invalid",
                "%s initiator %s is not a participant" % (what, initiator),
            )
        if "scores" not in entry:
            raise EngineError(
                "beat_record_invalid", "%s missing scores" % what
            )
        results = _screening_scores(entry, participants, grain, option_id, currents)
        initiator_passed = results[initiator]["passed"]
        non_passers = [
            pid
            for pid in participants
            if pid != initiator and not results[pid]["passed"]
        ]
        passers = [pid for pid in participants if results[pid]["passed"]]
        protagonist_won = _contest_protagonist_won(
            abc_ctx, segment_id, grain, participants[0], initiator,
            currents, entry.get("scores"),
        )
        if initiator_passed:
            expected = [
                (non, passer) for non in non_passers for passer in passers
                if not (protagonist_won is not None and participants[0] in (non, passer)
                        and initiator in (non, passer))
            ]
        else:
            expected = []
        entry["pk"] = _drawn_pk_records(
            segment_id, grain, "tendency:%s" % option_id, expected, results
        )
        won = {
            (row["non_passer"], row["passer"]): row["non_passer_won"]
            for row in entry["pk"]
        }
        duelists = [
            non for non in non_passers
            if not passers or any((non, p) in won for p in passers)
        ]
        survived = (
            initiator_passed
            and not _pk_blocked(duelists, passers, won)
            and protagonist_won is not True
        )
        if "survived" in entry and entry["survived"] is not None:
            if type(entry["survived"]) is not bool or entry["survived"] != survived:
                raise EngineError(
                    "beat_record_invalid",
                    "%s.survived does not match the scores and pk" % what,
                )
        entry["survived"] = survived


def _finalize_initiative(record, participants, grain, currents, segment_id,
                         escalated_actors=None, abc_ctx=None):
    block = record.get("initiative_screening")
    if block is None:
        return
    require_list(
        block, "grain %s initiative_screening" % grain, code="beat_record_invalid"
    )
    for i, entry in enumerate(block):
        what = "grain %s initiative_screening[%s]" % (grain, i)
        require_object(entry, what, code="beat_record_invalid")
        pid = entry.get("participant")
        if not isinstance(pid, str) or pid not in participants:
            raise EngineError(
                "beat_record_invalid",
                "%s.participant %s is not a participant" % (what, pid),
            )
        rungs = entry.get("rungs")
        require_list(rungs, "%s.rungs" % what, code="initiative_missing")
        passed = []
        for j, rung in enumerate(rungs):
            rwhat = "%s.rungs[%s]" % (what, j)
            require_object(rung, rwhat, code="beat_record_invalid")
            if j >= len(INITIATIVE_RUNGS):
                raise EngineError(
                    "beat_record_invalid",
                    "%s.rungs has %s entries; the ladder has %s rungs"
                    % (what, len(rungs), len(INITIATIVE_RUNGS)),
                )
            name = rung.get("rung")
            if name != INITIATIVE_RUNGS[j]:
                raise EngineError(
                    "beat_record_invalid",
                    "%s.rung must be %s; rungs are a prefix of the "
                    "ladder %s"
                    % (rwhat, INITIATIVE_RUNGS[j], "/".join(INITIATIVE_RUNGS)),
                )
            affected = rung.get("affected")
            if not isinstance(affected, str) or affected not in participants:
                raise EngineError(
                    "beat_record_invalid",
                    "%s.affected %s is not a participant" % (rwhat, affected),
                )
            if affected == pid:
                raise EngineError(
                    "beat_record_invalid",
                    "%s.affected is the participant himself" % rwhat,
                )
            if "scores" not in rung:
                raise EngineError(
                    "initiative_missing", "%s missing scores" % rwhat
                )
            results = _initiative_rung_results(
                rung, pid, affected, grain, name, currents
            )
            parties = [pid, affected]
            non_passers = [p for p in parties if not results[p]["passed"]]
            passers = [p for p in parties if results[p]["passed"]]
            protagonist_won = None
            if affected == participants[0]:
                protagonist_won = _contest_protagonist_won(
                    abc_ctx, segment_id, grain, participants[0], pid,
                    currents, rung.get("scores"),
                )
            expected = [
                (non, passer) for non in non_passers for passer in passers
                if not (protagonist_won is not None
                        and participants[0] in (non, passer))
            ]
            rung["pk"] = _drawn_pk_records(
                segment_id,
                grain,
                "initiative:%s:%s" % (pid, name),
                expected,
                results,
            )
            won = {
                (row["non_passer"], row["passer"]): row["non_passer_won"]
                for row in rung["pk"]
            }
            duelists = [
                non for non in non_passers
                if not passers or any((non, p) in won for p in passers)
            ]
            passed.append(
                not _pk_blocked(duelists, passers, won)
                and protagonist_won is not True
            )
        expected_rung = INITIATIVE_RUNGS[0]
        for j, ok in enumerate(passed):
            if ok:
                expected_rung = INITIATIVE_RUNGS[j]
        if "adopted_rung" in entry and entry["adopted_rung"] is not None:
            if entry["adopted_rung"] != expected_rung:
                raise EngineError(
                    "initiative_adoption_mismatch",
                    "%s.adopted_rung is %s; the adjudication adopts %s "
                    "— the highest passing rung, or %s when no rung "
                    "passes"
                    % (what, entry["adopted_rung"], expected_rung, INITIATIVE_RUNGS[0]),
                )
        if escalated_actors and pid not in escalated_actors and expected_rung in (
            "imitate_seen", "act_independently"
        ):
            raise EngineError(
                "initiative_cap_exceeded",
                "grain %s %s is not a diced executor; the actor's initiative "
                "caps at observe/approach/intervene_verbally and joining runs only "
                "through invitation (adjudication adopted %s)"
                % (grain, pid, expected_rung),
            )
        entry["adopted_rung"] = expected_rung


def _participant_ids(participants):
    if not isinstance(participants, list):
        raise EngineError("beat_record_invalid", "participants must be a list")
    out = []
    for pid in participants:
        text = str(pid)
        if text not in out:
            out.append(text)
    return out


def _is_strict_int(value):
    return type(value) is int


def _grain_currents(currents, grain):
    """The currents one grain is judged against.

    `currents` may carry `shame_at_grain`: {pid: {grain: value}} —
    the shame each participant carries at that grain's start under
    per-beat shame accounting, frozen next to the beat records. When
    present, that grain's personal rows judge willingness with the
    trajectory value in place of the segment-start shame. Without
    the key the map is returned unchanged (pre-existing behaviour).
    """
    if not isinstance(currents, dict):
        return currents
    table = currents.get("shame_at_grain")
    if not isinstance(table, dict):
        return currents
    personal = currents.get("personal")
    if not isinstance(personal, dict):
        return currents
    adjusted = None
    for pid, per_grain in table.items():
        if not isinstance(per_grain, dict):
            continue
        value = per_grain.get(str(grain), per_grain.get(grain))
        if type(value) is not int:
            continue
        row = personal.get(pid)
        if not isinstance(row, dict):
            continue
        if adjusted is None:
            adjusted = dict(currents)
            adjusted["personal"] = {
                key: dict(item) if isinstance(item, dict) else item
                for key, item in personal.items()
            }
        adjusted["personal"][pid]["shame"] = value
    return adjusted if adjusted is not None else currents


def _validate_one_beat(
    beat, participants, expected_paths, index, currents,
    declared_options=frozenset(), require_initiative=False,
    require_adjudication=False, segment_id=None,
    require_mechanism_diversity=False, abc_ctx=None, axes_ctx=None,
    require_premise_clean=False
):
    what = "beats[%s]" % index
    require_object(beat, what, code="beat_record_invalid")
    grain = beat.get("grain")
    if not _is_strict_int(grain) or grain < 1 or grain > 5:
        raise EngineError(
            "beat_record_invalid",
            "%s.grain must be an integer 1..5" % what,
        )
    currents = _grain_currents(currents, grain)
    engine_pk = beat.get("pk_source") == PK_SOURCE_ENGINE
    if engine_pk and segment_id is None:
        raise EngineError(
            "beat_record_invalid",
            "%s carries program-drawn pk but no segment id was "
            "supplied, so the draw cannot be recomputed" % what,
        )

    def draw_for(context):
        if not engine_pk:
            return None
        return _draw_factory(segment_id, grain, context)

    groups = _check_actor_groups_shape(beat, participants, grain, abc_ctx)
    if groups is not None:
        _require_actor_groups_coverage(beat, grain, abc_ctx)
        survivors = _validate_screening(
            beat, participants, grain, declared_options, currents, draw_for,
            abc_ctx=abc_ctx, segment_id=segment_id,
        )
        _validate_initiative_screening(
            beat, participants, grain, currents, require_initiative,
            draw_for, escalated_actors=(abc_ctx or {}).get("escalated_actors"),
            exempt={g["actor"] for g in groups},
            abc_ctx=abc_ctx, segment_id=segment_id,
        )
        adopted_paths = []
        for group in groups:
            actor = group["actor"]
            if group.get("stand_down") is not None:
                continue
            gpaths = group["paths"]
            if len(gpaths) != expected_paths:
                raise EngineError(
                    "beat_path_count_mismatch",
                    "grain %s actor_group %s has %s paths, adopted tier "
                    "requires %s" % (grain, actor, len(gpaths), expected_paths),
                )
            if require_mechanism_diversity and len(gpaths) >= 2:
                families = []
                for path in gpaths:
                    family = path.get("mechanism_family") if isinstance(path, dict) else None
                    if not isinstance(family, str) or not family.strip():
                        raise EngineError(
                            "path_mechanism_monopoly",
                            "grain %s actor_group %s path %s carries no "
                            "mechanism_family" % (grain, actor, path.get("path_id") if isinstance(path, dict) else "?"),
                        )
                    families.append(family.strip())
                if len(set(families)) < 2:
                    raise EngineError(
                        "path_mechanism_monopoly",
                        "grain %s actor_group %s paths all sit in mechanism "
                        "family %s" % (grain, actor, families[0]),
                    )
            mechanisms = {}
            passed = []
            for pi, path in enumerate(gpaths):
                passed.append(_validate_one_path(
                    path, gpaths, participants, grain, pi, mechanisms,
                    currents, survivors, draw_for,
                    context_prefix="%s:" % actor, abc_ctx=abc_ctx,
                ))
            # Adoption mirror per group: first passing path adopted.
            first = next((i for i, ok in enumerate(passed) if ok), None)
            expected_id = gpaths[first]["path_id"] if first is not None else None
            if group.get("adopted_path_id") != expected_id:
                raise EngineError(
                    "beat_record_invalid",
                    "grain %s actor_group %s adopted_path_id %r does not "
                    "name the actor's first passing path %r"
                    % (grain, actor, group.get("adopted_path_id"), expected_id),
                )
            for i, path in enumerate(gpaths):
                expect = first is not None and i == first
                if path.get("adopted") is not expect or path.get("mandatory_goal") is not expect:
                    raise EngineError(
                        "beat_record_invalid",
                        "grain %s actor_group %s path %s adopted/mandatory "
                        "flags do not match adjudication"
                        % (grain, actor, path.get("path_id")),
                    )
            if first is not None:
                adopted_paths.append(gpaths[first])
        _validate_abc_landing(
            beat, adopted_paths, participants, grain, currents,
            segment_id, abc_ctx
        )
        woke = _axes_beat_check(
            beat, adopted_paths, 0 if adopted_paths else None,
            participants, grain, segment_id, axes_ctx, finalize=False,
            currents=currents, abc_ctx=abc_ctx,
        )
        return grain, woke
    _require_actor_groups_coverage(beat, grain, abc_ctx)
    if beat.get("stand_down") is not None:
        # Stand-down form: the main actor does not act this beat, and
        # the record declares it as an adjudication product instead
        # of candidate paths. Path count and adoption do not apply;
        # tendency and initiative screening still run.
        _validate_stand_down(beat, participants, grain)
        _validate_screening(
            beat, participants, grain, declared_options, currents, draw_for,
            abc_ctx=abc_ctx, segment_id=segment_id,
        )
        _validate_initiative_screening(
            beat, participants, grain, currents, require_initiative, draw_for,
            escalated_actors=(abc_ctx or {}).get("escalated_actors"),
            abc_ctx=abc_ctx, segment_id=segment_id,
        )
        _validate_abc_landing(
            beat, [], participants, grain, currents, segment_id, abc_ctx
        )
        woke = _axes_beat_check(
            beat, [], None, participants, grain, segment_id,
            axes_ctx, finalize=False, currents=currents, abc_ctx=abc_ctx,
        )
        return grain, woke
    require_keys(beat, _BEAT_FIELDS, what, code="beat_record_invalid")
    paths = require_list(beat["paths"], "%s.paths" % what, code="beat_record_invalid")
    if require_adjudication and not paths:
        raise EngineError(
            "beat_unadjudicated",
            "grain %s has no paths and no stand_down record; a beat "
            "in which the main actor does not act must be an "
            "adjudication product filed as stand_down" % grain,
        )
    if len(paths) != expected_paths:
        raise EngineError(
            "beat_path_count_mismatch",
            "grain %s has %s paths, adopted tier requires %s"
            % (grain, len(paths), expected_paths),
        )
    if require_mechanism_diversity and len(paths) >= 2:
        # Mechanism competition (Q34(1)): with two or more candidate
        # paths the candidates must compete by mechanism family, not
        # by extent — extent is computed inside the adopted path by
        # the ladder descent (Q38(4)). A beat whose paths all sit in
        # one family (or carry no family labels) is a monopoly.
        families = []
        for path in paths:
            family = path.get("mechanism_family") if isinstance(path, dict) else None
            if not isinstance(family, str) or not family.strip():
                raise EngineError(
                    "path_mechanism_monopoly",
                    "grain %s path %s carries no mechanism_family; at "
                    "certification every path in a multi-path beat "
                    "must name its mechanism family"
                    % (grain, path.get("path_id") if isinstance(path, dict) else "?"),
                )
            families.append(family.strip())
        if len(set(families)) < 2:
            raise EngineError(
                "path_mechanism_monopoly",
                "grain %s paths all sit in mechanism family %s; "
                "candidate paths must span at least two mechanism "
                "families" % (grain, families[0]),
            )
    survivors = _validate_screening(
        beat, participants, grain, declared_options, currents, draw_for,
        abc_ctx=abc_ctx, segment_id=segment_id,
    )
    _validate_initiative_screening(
        beat, participants, grain, currents, require_initiative, draw_for,
        escalated_actors=(abc_ctx or {}).get("escalated_actors"),
        abc_ctx=abc_ctx, segment_id=segment_id,
    )
    mechanisms = {}
    passed = []
    for pi, path in enumerate(paths):
        passed.append(
            _validate_one_path(
                path, paths, participants, grain, pi, mechanisms, currents,
                survivors, draw_for,
                require_premise_clean=require_premise_clean,
                abc_ctx=abc_ctx,
            )
        )
    _validate_adoption(beat, paths, passed, grain)
    _validate_extent_descent(beat, paths, participants, grain, currents, segment_id)
    _validate_abc_landing(
        beat, paths, participants, grain, currents, segment_id, abc_ctx
    )
    woke = _axes_beat_check(
        beat, paths, None, participants, grain, segment_id,
        axes_ctx, finalize=False, currents=currents, abc_ctx=abc_ctx,
    )
    if require_adjudication and beat.get("adopted_path_id") is None:
        raise EngineError(
            "beat_unadjudicated",
            "grain %s has neither an adopted path nor a stand_down "
            "record; a beat in which the main actor does not act must "
            "be an adjudication product filed as stand_down" % grain,
        )
    return grain, woke


def _validate_one_path(
    path, paths, participants, grain, index, mechanisms, currents,
    survivors=frozenset(), draw_for=None, require_premise_clean=False,
    context_prefix="", abc_ctx=None
):
    what = "grain %s paths[%s]" % (grain, index)
    require_object(path, what, code="beat_record_invalid")
    require_keys(path, _PATH_FIELDS, what, code="beat_record_invalid")
    path_id = _require_nonempty_str(path["path_id"], "%s.path_id" % what, "beat_record_invalid")
    for earlier in paths[:index]:
        if isinstance(earlier, dict) and earlier.get("path_id") == path_id:
            raise EngineError(
                "beat_record_invalid",
                "grain %s duplicate path_id %s" % (grain, path_id),
            )
    mechanism = _require_nonempty_str(
        path["mechanism"], "%s.mechanism" % what, "beat_record_invalid"
    )
    # Exact string match only. Detail-only variants are an operator call.
    if mechanism in mechanisms:
        raise EngineError(
            "beat_duplicate_mechanism",
            "grain %s paths %s and %s have the same mechanism"
            % (grain, mechanisms[mechanism], path_id),
        )
    mechanisms[mechanism] = path_id
    # Optional new-contract fields (2026-12-10): shape-checked
    # whenever present, required only where a gate arms them. Stock
    # records carry neither and stay valid.
    family = path.get("mechanism_family")
    if family is not None and (not isinstance(family, str) or not family.strip()):
        raise EngineError(
            "beat_record_invalid",
            "%s.mechanism_family must be a non-empty string" % what,
        )
    if path.get("extent_ladder") is not None:
        _validate_extent_ladder(path["extent_ladder"], "%s.extent_ladder" % what)
    _validate_exclusion_note(path, paths, index, grain, path_id)
    _validate_premises(path, grain, path_id, require_premise_clean)
    _validate_assignments(path, participants, grain, path_id)
    _validate_realizes_options(path, survivors, grain, path_id)
    results = _validate_scores(path, participants, grain, path_id, currents)
    draw = draw_for("path:%s%s" % (context_prefix, path_id)) if draw_for is not None else None
    return _validate_pk(path, participants, results, grain, path_id, draw,
                        abc_ctx=abc_ctx, protagonist=participants[0])


def _validate_exclusion_note(path, paths, index, grain, path_id):
    note = path["exclusion_note"]
    what = "grain %s path %s exclusion_note" % (grain, path_id)
    if index == 0:
        if note is not None:
            raise EngineError(
                "beat_record_invalid",
                "%s must be null on the first path" % what,
            )
        return
    require_object(note, what, code="beat_record_invalid")
    require_keys(note, _EXCLUSION_FIELDS, what, code="beat_record_invalid")
    excluded = require_list(
        note["excluded_path_ids"],
        "%s.excluded_path_ids" % what,
        code="beat_record_invalid",
    )
    prior = []
    for earlier in paths[:index]:
        if isinstance(earlier, dict) and isinstance(earlier.get("path_id"), str):
            prior.append(earlier["path_id"])
    for item in excluded:
        if not isinstance(item, str) or not item.strip():
            raise EngineError(
                "beat_record_invalid",
                "%s.excluded_path_ids must be non-empty strings" % what,
            )
    if set(excluded) != set(prior) or len(excluded) != len(set(excluded)):
        raise EngineError(
            "beat_record_invalid",
            "%s must name every earlier path" % what,
        )
    _require_nonempty_str(
        note["mechanism_difference"],
        "%s.mechanism_difference" % what,
        "beat_record_invalid",
    )


_PREMISE_DIRECTOR_META = re.compile(
    r"ignition|basis\.ignition|seed_pools|abc_columns|b_ceiling|"
    r"class_driver|next_step_targets|ignition|diced|direction ceiling|"
    r"landed coordinate|executor roster|\broll\b|p\s*=\s*0\.\d+",
    re.IGNORECASE,
)


def _validate_premises(path, grain, path_id, require_premise_clean=False):
    facts = require_list(
        path["premise_facts"],
        "grain %s path %s premise_facts" % (grain, path_id),
        code="beat_record_invalid",
    )
    for i, fact in enumerate(facts):
        what = "grain %s path %s premise_facts[%s]" % (grain, path_id, i)
        require_object(fact, what, code="beat_record_invalid")
        require_keys(fact, _PREMISE_FIELDS, what, code="beat_record_invalid")
        _require_nonempty_str(fact["fact"], "%s.fact" % what, "beat_record_invalid")
        _require_nonempty_str(fact["ref"], "%s.ref" % what, "beat_record_invalid")
        # Director-layer leak fix (2026-12-16): premises are scene
        # facts established at beat start, never ignition mechanics
        # (p / roll / diced roster) the characters cannot know.
        # Armed only at certification: stock segments certified
        # before this gate keep their premises (never rewritten);
        # close/verify re-validation leaves it off, same contract
        # as require_initiative / require_mechanism_diversity.
        for field in ("fact", "ref"):
            if require_premise_clean and _PREMISE_DIRECTOR_META.search(str(fact[field])):
                raise EngineError(
                    "beat_premise_director_meta",
                    "%s.%s carries director-layer ignition metadata: "
                    "premises may only cite scene facts" % (what, field),
                )
        _validate_established_at(fact["established_at"], grain, what)


def _validate_established_at(value, grain, what):
    if value == "segment_start":
        return
    if not isinstance(value, str):
        raise EngineError(
            "beat_record_invalid",
            "%s.established_at must be a string" % what,
        )
    match = _BEAT_FROZEN_END.match(value)
    if not match:
        raise EngineError(
            "beat_record_invalid",
            "%s.established_at must be segment_start or beat_<n>_frozen_end" % what,
        )
    number = int(match.group(1))
    if number == grain:
        raise EngineError(
            "beat_premise_from_current_beat",
            "%s.established_at %s cites this beat" % (what, value),
        )
    if number > grain:
        raise EngineError(
            "beat_record_invalid",
            "%s.established_at %s is not before this beat" % (what, value),
        )


def _validate_assignments(path, participants, grain, path_id):
    assignments = path["assignments"]
    what = "grain %s path %s assignments" % (grain, path_id)
    require_object(assignments, what, code="beat_record_invalid")
    unknown = [key for key in assignments if key not in participants]
    if unknown:
        raise EngineError(
            "beat_record_invalid",
            "%s names unknown participants: %s" % (what, ", ".join(unknown)),
        )
    for pid in participants:
        if pid not in assignments:
            raise EngineError(
                "beat_record_invalid",
                "%s missing %s" % (what, pid),
            )
        _require_nonempty_str(
            assignments[pid], "%s.%s" % (what, pid), "beat_record_invalid"
        )


def _score_bool(entry, key, what):
    if key not in entry or entry[key] is None:
        return False
    value = entry[key]
    if type(value) is not bool:
        raise EngineError(
            "beat_record_invalid",
            "%s.%s must be a boolean" % (what, key),
        )
    return value


def _score_initiator(entry, pid, participants, what):
    if "initiator" not in entry or entry["initiator"] is None:
        return None
    initiator = entry["initiator"]
    if not isinstance(initiator, str) or not initiator.strip():
        raise EngineError(
            "beat_record_invalid",
            "%s.initiator is empty" % what,
        )
    if initiator not in participants:
        raise EngineError(
            "beat_record_invalid",
            "%s.initiator %s is not a participant" % (what, initiator),
        )
    if initiator == pid:
        raise EngineError(
            "beat_record_invalid",
            "%s.initiator is the actor" % what,
        )
    return initiator


def _personal_row(currents, pid):
    if not isinstance(currents, dict):
        return empty_personal()
    personal = currents.get("personal")
    if not isinstance(personal, dict):
        return empty_personal()
    row = personal.get(pid)
    if not isinstance(row, dict):
        return empty_personal()
    return row


def _validate_scores(path, participants, grain, path_id, currents, check_tags=True):
    """Return pid → ledger result. The willingness total is not stored.

    `check_tags=False` skips the resistance-tag check: the tag depends
    on adoption, and at program-draw finalization adoption is decided
    only after the rolls are drawn, so the finalizer computes results
    first and sets the tags itself."""
    scores = path["scores"]
    what = "grain %s path %s scores" % (grain, path_id)
    require_object(scores, what, code="beat_record_invalid")
    unknown = [key for key in scores if key not in participants]
    if unknown:
        raise EngineError(
            "beat_record_invalid",
            "%s names unknown participants: %s" % (what, ", ".join(unknown)),
        )
    adopted = path.get("adopted") is True
    out = {}
    for pid in participants:
        if pid not in scores:
            raise EngineError(
                "beat_record_invalid",
                "%s missing %s" % (what, pid),
            )
        entry = scores[pid]
        entry_what = "%s.%s" % (what, pid)
        require_object(entry, entry_what, code="beat_record_invalid")
        if "score" in entry or "willingness" in entry:
            raise EngineError(
                "beat_record_invalid",
                "%s must not carry a hand-written willingness" % entry_what,
            )
        require_keys(entry, _SCORE_FIELDS, entry_what, code="beat_record_invalid")
        base = require_base_attitude(
            entry["base_attitude"], "%s.base_attitude" % entry_what, "beat_record_invalid"
        )
        require_citations(
            entry["citations"],
            "%s.citations" % entry_what,
            "beat_record_invalid",
        )
        initiator = _score_initiator(entry, pid, participants, entry_what)
        intimate = _score_bool(entry, "intimate", entry_what)
        in_progress = _score_bool(entry, "in_progress", entry_what)
        task_or_remedy = _score_bool(entry, "task_or_remedy", entry_what)
        if initiator is None:
            obedience = None
            intimacy = None
        else:
            cell = pair_cell(currents, pid, initiator) or {}
            obedience = cell.get("obedience", 0)
            intimacy = cell.get("intimacy", 0)
        result = ledger(
            base_attitude=base,
            personal=_personal_row(currents, pid),
            obedience=obedience,
            intimacy=intimacy,
            intimate=intimate,
            in_progress=in_progress,
            task_or_remedy=task_or_remedy,
        )
        if check_tags:
            _validate_resistance_tag(entry, result, adopted, entry_what)
        out[pid] = result
    return out


def _validate_resistance_tag(entry, result, adopted, what):
    """The program picks the tier. The file may only echo it."""
    expected = result["resistance_label"] if adopted else None
    if "resistance_label" not in entry or entry["resistance_label"] is None:
        stored = None
    else:
        stored = entry["resistance_label"]
        if not isinstance(stored, str) or not stored.strip():
            raise EngineError(
                "beat_record_invalid",
                "%s.resistance_label is empty" % what,
            )
    if stored != expected:
        if expected is None:
            raise EngineError(
                "beat_record_invalid",
                "%s.resistance_label is set when this path does not require one" % what,
            )
        raise EngineError(
            "beat_record_invalid",
            "%s.resistance_label must be %s" % (what, expected),
        )


# ---------------------------------------------------------------------------
# Program-drawn PK rolls (2026-12-10 ruling: dice must be program-drawn, never
# borrowed from results). Every PK roll — path PK, tendency screening PK, initiative
# rung PK — is drawn by the engine at `segment beats` certification,
# never filed by the executor. The draw is deterministic: the seed is
# the segment id, the grain, the duel context and the two parties, so
# verify recomputes the identical rolls for any record stamped
# pk_source="engine". Records without the stamp keep the legacy
# filed-roll contract and are exempt from recomputation.

PK_SOURCE_ENGINE = "engine"
_PK_DRAW_VERSION = "cabin-pk-v1"


def draw_pk_roll(segment_id, grain, context, non_passer, passer, side, die_cap):
    """One deterministic program draw for one side of one duel.

    The die runs 1..die_cap. A cap below 1 still draws (as 1), so a
    finalized record always carries a roll for every expected duel.
    """
    seed = "|".join(
        [
            _PK_DRAW_VERSION,
            str(segment_id),
            str(grain),
            str(context),
            str(non_passer),
            str(passer),
            str(side),
        ]
    )
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return 1 + int.from_bytes(digest[:8], "big") % max(1, die_cap)


def _draw_factory(segment_id, grain, context):
    """A draw callable for one duel context, or None in legacy mode."""

    def draw(non, passer, cap_non, cap_passer):
        return (
            draw_pk_roll(
                segment_id, grain, context, non, passer, "non_passer", cap_non
            ),
            draw_pk_roll(
                segment_id, grain, context, non, passer, "passer", cap_passer
            ),
        )

    return draw


def _drawn_pk_records(segment_id, grain, context, expected, results):
    """Build the pk rows for the expected duels from program draws."""
    records = []
    for non, passer in expected:
        roll_non = draw_pk_roll(
            segment_id,
            grain,
            context,
            non,
            passer,
            "non_passer",
            results[non]["die_cap"],
        )
        roll_passer = draw_pk_roll(
            segment_id,
            grain,
            context,
            non,
            passer,
            "passer",
            results[passer]["die_cap"],
        )
        records.append(
            {
                "non_passer": non,
                "passer": passer,
                "roll_non_passer": roll_non,
                "roll_passer": roll_passer,
                "non_passer_won": roll_non > roll_passer,
            }
        )
    return records


def _pk_blocked(non_passers, passers, won):
    """True when some non-passer won every duel (or had none to win)."""
    for non in non_passers:
        duels = [won[(non, passer)] for passer in passers]
        if not duels or all(duels):
            return True
    return False


def _validate_pk(path, participants, results, grain, path_id, draw=None,
                 abc_ctx=None, protagonist=None):
    """Return True when this path passes.

    A non-passer with no duel (every participant is below 60) has won
    all of their duels and blocks the path. A tie is not a win. The die
    is 1 through the ledger total in tenths, divided by 10 toward −∞.
    """
    pk = path["pk"]
    what = "grain %s path %s pk" % (grain, path_id)
    require_list(pk, what, code="beat_record_invalid")
    non_passers = [pid for pid in participants if not results[pid]["passed"]]
    passers = [pid for pid in participants if results[pid]["passed"]]
    expected = [
        (non, passer) for non in non_passers for passer in passers
        if not _contest_pair_excluded(abc_ctx, protagonist, non, passer)
    ]
    if len(pk) != len(expected):
        raise EngineError(
            "beat_record_invalid",
            "%s has %s records, expected %s" % (what, len(pk), len(expected)),
        )
    seen = {}
    expected_set = set(expected)
    for i, rec in enumerate(pk):
        rec_what = "%s[%s]" % (what, i)
        require_object(rec, rec_what, code="beat_record_invalid")
        require_keys(rec, _PK_FIELDS, rec_what, code="beat_record_invalid")
        non = rec["non_passer"]
        passer = rec["passer"]
        if not isinstance(non, str) or not isinstance(passer, str):
            raise EngineError(
                "beat_record_invalid",
                "%s non_passer and passer must be strings" % rec_what,
            )
        pair = (non, passer)
        if pair not in expected_set:
            raise EngineError(
                "beat_record_invalid",
                "%s pair (%s, %s) is not a non-passer/passer pair" % (rec_what, non, passer),
            )
        if pair in seen:
            raise EngineError(
                "beat_record_invalid",
                "%s duplicate pair (%s, %s)" % (rec_what, non, passer),
            )
        roll_non = rec["roll_non_passer"]
        roll_passer = rec["roll_passer"]
        if draw is not None:
            expected_rolls = draw(
                non, passer, results[non]["die_cap"], results[passer]["die_cap"]
            )
            if (roll_non, roll_passer) != expected_rolls:
                raise EngineError(
                    "beat_record_invalid",
                    "%s rolls do not match the program draw" % rec_what,
                )
        else:
            _check_roll(roll_non, results[non]["die_cap"], "%s.roll_non_passer" % rec_what)
            _check_roll(roll_passer, results[passer]["die_cap"], "%s.roll_passer" % rec_what)
        won = rec["non_passer_won"]
        if type(won) is not bool:
            raise EngineError(
                "beat_record_invalid",
                "%s.non_passer_won must be a boolean" % rec_what,
            )
        if won is not (roll_non > roll_passer):
            raise EngineError(
                "beat_record_invalid",
                "%s.non_passer_won does not match the rolls" % rec_what,
            )
        seen[pair] = won
    duelists = [
        non for non in non_passers
        if not passers or any((non, p) in seen for p in passers)
    ]
    return not _pk_blocked(duelists, passers, seen)


_SCREENING_FIELDS = ("option_id", "initiator", "scores", "pk", "survived")


def _validate_realizes_options(path, survivors, grain, path_id):
    realized = path.get("realizes_options")
    if realized is None:
        return
    what = "grain %s path %s realizes_options" % (grain, path_id)
    require_list(realized, what, code="beat_record_invalid")
    seen = set()
    for oid in realized:
        if not isinstance(oid, str) or oid not in survivors:
            raise EngineError(
                "beat_record_invalid",
                "%s names tendency option %s, which did not survive this "
                "grain's screening" % (what, oid),
            )
        if oid in seen:
            raise EngineError(
                "beat_record_invalid", "%s duplicates tendency %s" % (what, oid)
            )
        seen.add(oid)


def _validate_screening(
    beat, participants, grain, declared_options, currents, draw_for=None,
    abc_ctx=None, segment_id=None
):
    """Validate one grain's tendency_screening; return surviving option ids.

    Screening is the qualification round for direction-declared tendency
    options (V23): the initiator's willingness and every affected party's
    willingness are recomputed from the ledger, an affected non-passer
    blocks only by winning all duels against the passers (the initiator
    among them), and the stored `survived` flag must match the recomputed
    outcome. Options the direction never declared are invalid here.
    """
    screening = beat.get("tendency_screening")
    if screening is None:
        return set()
    require_list(
        screening, "grain %s tendency_screening" % grain, code="beat_record_invalid"
    )
    survivors = set()
    seen = set()
    for i, entry in enumerate(screening):
        what = "grain %s tendency_screening[%s]" % (grain, i)
        require_object(entry, what, code="beat_record_invalid")
        require_keys(entry, _SCREENING_FIELDS, what, code="beat_record_invalid")
        option_id = entry["option_id"]
        if not isinstance(option_id, str) or option_id not in declared_options:
            raise EngineError(
                "beat_record_invalid",
                "%s names tendency option %s, which the direction did not "
                "declare" % (what, option_id),
            )
        if option_id in seen:
            raise EngineError(
                "beat_record_invalid", "%s duplicates tendency %s" % (what, option_id)
            )
        seen.add(option_id)
        initiator = entry["initiator"]
        if initiator not in participants:
            raise EngineError(
                "beat_record_invalid",
                "%s initiator %s is not a participant" % (what, initiator),
            )
        results = _screening_scores(entry, participants, grain, option_id, currents)
        draw = (
            draw_for("tendency:%s" % option_id) if draw_for is not None else None
        )
        survived = _validate_screening_pk(
            entry, participants, results, grain, option_id, draw,
            abc_ctx=abc_ctx, segment_id=segment_id,
            protagonist=participants[0], currents=currents,
        )
        declared = entry["survived"]
        if type(declared) is not bool or declared != survived:
            raise EngineError(
                "beat_record_invalid",
                "%s.survived does not match the scores and pk" % what,
            )
        if survived:
            survivors.add(option_id)
    return survivors


def _screening_scores(entry, participants, grain, option_id, currents):
    """Ledger results for one screened option. Pair terms price every
    scorer against the option's initiator; the initiator's own row carries
    no pair terms (self-initiated, as a path score with no initiator)."""
    scores = entry["scores"]
    what = "grain %s tendency %s scores" % (grain, option_id)
    require_object(scores, what, code="beat_record_invalid")
    unknown = [key for key in scores if key not in participants]
    if unknown:
        raise EngineError(
            "beat_record_invalid",
            "%s names unknown participants: %s" % (what, ", ".join(unknown)),
        )
    initiator = entry["initiator"]
    out = {}
    for pid in participants:
        if pid not in scores:
            raise EngineError(
                "beat_record_invalid", "%s missing %s" % (what, pid)
            )
        row = scores[pid]
        row_what = "%s.%s" % (what, pid)
        require_object(row, row_what, code="beat_record_invalid")
        if "score" in row or "willingness" in row:
            raise EngineError(
                "beat_record_invalid",
                "%s must not carry a hand-written willingness" % row_what,
            )
        require_keys(row, _SCORE_FIELDS, row_what, code="beat_record_invalid")
        base = require_base_attitude(
            row["base_attitude"], "%s.base_attitude" % row_what, "beat_record_invalid"
        )
        require_citations(
            row["citations"], "%s.citations" % row_what, "beat_record_invalid"
        )
        intimate = _score_bool(row, "intimate", row_what)
        in_progress = _score_bool(row, "in_progress", row_what)
        task_or_remedy = _score_bool(row, "task_or_remedy", row_what)
        if pid == initiator:
            obedience = None
            intimacy = None
        else:
            cell = pair_cell(currents, pid, initiator) or {}
            obedience = cell.get("obedience", 0)
            intimacy = cell.get("intimacy", 0)
        out[pid] = ledger(
            base_attitude=base,
            personal=_personal_row(currents, pid),
            obedience=obedience,
            intimacy=intimacy,
            intimate=intimate,
            in_progress=in_progress,
            task_or_remedy=task_or_remedy,
        )
    return out


def _validate_screening_pk(entry, participants, results, grain, option_id, draw=None,
                           abc_ctx=None, segment_id=None, protagonist=None,
                           currents=None):
    """Return True when the option survives: the initiator passes and no
    affected non-passer blocks. A non-passer blocks only by winning every
    duel against the passers; a tie is not a win. Mirrors _validate_pk
    with the initiator excluded from the non-passer side."""
    pk = entry["pk"]
    what = "grain %s tendency %s pk" % (grain, option_id)
    require_list(pk, what, code="beat_record_invalid")
    initiator = entry["initiator"]
    initiator_passed = results[initiator]["passed"]
    non_passers = [
        pid for pid in participants if pid != initiator and not results[pid]["passed"]
    ]
    passers = [pid for pid in participants if results[pid]["passed"]]
    protagonist_won = _contest_protagonist_won(
        abc_ctx, segment_id, grain, protagonist, initiator,
        currents, entry.get("scores"),
    ) if protagonist else None
    if initiator_passed:
        expected = [
            (non, passer) for non in non_passers for passer in passers
            if not (protagonist_won is not None and protagonist in (non, passer)
                    and initiator in (non, passer))
        ]
    else:
        expected = []
    if len(pk) != len(expected):
        raise EngineError(
            "beat_record_invalid",
            "%s has %s records, expected %s" % (what, len(pk), len(expected)),
        )
    seen = {}
    expected_set = set(expected)
    for i, rec in enumerate(pk):
        rec_what = "%s[%s]" % (what, i)
        require_object(rec, rec_what, code="beat_record_invalid")
        require_keys(rec, _PK_FIELDS, rec_what, code="beat_record_invalid")
        non = rec["non_passer"]
        passer = rec["passer"]
        if not isinstance(non, str) or not isinstance(passer, str):
            raise EngineError(
                "beat_record_invalid",
                "%s non_passer and passer must be strings" % rec_what,
            )
        pair = (non, passer)
        if pair not in expected_set:
            raise EngineError(
                "beat_record_invalid",
                "%s pair (%s, %s) is not a non-passer/passer pair"
                % (rec_what, non, passer),
            )
        if pair in seen:
            raise EngineError(
                "beat_record_invalid",
                "%s duplicate pair (%s, %s)" % (rec_what, non, passer),
            )
        roll_non = rec["roll_non_passer"]
        roll_passer = rec["roll_passer"]
        if draw is not None:
            expected_rolls = draw(
                non, passer, results[non]["die_cap"], results[passer]["die_cap"]
            )
            if (roll_non, roll_passer) != expected_rolls:
                raise EngineError(
                    "beat_record_invalid",
                    "%s rolls do not match the program draw" % rec_what,
                )
        else:
            _check_roll(roll_non, results[non]["die_cap"], "%s.roll_non_passer" % rec_what)
            _check_roll(roll_passer, results[passer]["die_cap"], "%s.roll_passer" % rec_what)
        won = rec["non_passer_won"]
        if type(won) is not bool:
            raise EngineError(
                "beat_record_invalid",
                "%s.non_passer_won must be a boolean" % rec_what,
            )
        if won is not (roll_non > roll_passer):
            raise EngineError(
                "beat_record_invalid",
                "%s.non_passer_won does not match the rolls" % rec_what,
            )
        seen[pair] = won
    duelists = [
        non for non in non_passers
        if not passers or any((non, p) in seen for p in passers)
    ]
    return (
        initiator_passed
        and not _pk_blocked(duelists, passers, seen)
        and protagonist_won is not True
    )


# Q30(10): the per-participant initiative ladder, lowest rung first. A
# screened participant's rungs are a prefix of this ladder, cut at the
# highest rung the actor's archive experience and the established facts reach.
INITIATIVE_RUNGS = ("observe", "approach", "intervene_verbally", "imitate_seen", "act_independently")
_INITIATIVE_ENTRY_FIELDS = ("participant", "rungs", "adopted_rung")
_INITIATIVE_RUNG_FIELDS = ("rung", "affected", "scores", "pk")


def _validate_initiative_screening(
    beat, participants, grain, currents, required, draw_for=None,
    escalated_actors=None, exempt=None, abc_ctx=None, segment_id=None
):
    """Validate one grain's initiative_screening (Q30(10)).

    Every present participant except the protagonist (participants[0],
    the engine's convention) and the beat's main actor — the one
    non-protagonist who may stay unscreened — must carry an entry
    adjudicating the actor's own initiative ladder for this beat. A bystander's
    stillness is legal only as an adjudicated outcome: each rung is
    scored for the actor and for the party it affects, willingness is
    recomputed from the ledger, a non-passer blocks only by winning
    every duel, and `adopted_rung` must be the highest passing rung —
    or observe when no rung passes.

    `required` is armed only by `segment beats` certification of a
    multi_escalated segment with a screenable bystander (3+ participants).
    A two-person segment has nobody to screen: the block may be absent
    or an empty list. Whenever the block is present it is validated in
    full, at any gate.
    """
    block = beat.get("initiative_screening")
    if block is None:
        if exempt is not None and set(exempt) == {
            p for p in participants if p != participants[0]
        }:
            return
        if required:
            raise EngineError(
                "initiative_missing",
                "grain %s has no initiative_screening; a multi_escalated beat "
                "record must adjudicate every present participant's own "
                "initiative" % grain,
            )
        return
    require_list(
        block, "grain %s initiative_screening" % grain, code="beat_record_invalid"
    )
    if len(participants) < 2:
        return
    protagonist = participants[0]
    seen = set()
    for i, entry in enumerate(block):
        what = "grain %s initiative_screening[%s]" % (grain, i)
        require_object(entry, what, code="beat_record_invalid")
        require_keys(entry, _INITIATIVE_ENTRY_FIELDS, what, code="initiative_missing")
        pid = entry["participant"]
        if not isinstance(pid, str) or pid not in participants:
            raise EngineError(
                "beat_record_invalid",
                "%s.participant %s is not a participant" % (what, pid),
            )
        if pid == protagonist:
            raise EngineError(
                "initiative_missing",
                "%s screens the protagonist %s; the protagonist initiative runs on the "
                "main ladder, not in initiative_screening" % (what, pid),
            )
        if pid in seen:
            raise EngineError(
                "initiative_missing",
                "%s duplicates participant %s" % (what, pid),
            )
        seen.add(pid)
        _validate_initiative_entry(
            entry, participants, grain, currents, what, draw_for,
            escalated_actors=escalated_actors, abc_ctx=abc_ctx,
            segment_id=segment_id,
        )
    unscreened = [p for p in participants if p != protagonist and p not in seen]
    if exempt is not None:
        # v1.95 actor_groups: every group actor adjudicates on the actor's
        # own ladder; screening covers only the remaining present
        # non-protagonists.
        if set(unscreened) != set(exempt):
            raise EngineError(
                "initiative_missing",
                "grain %s initiative_screening leaves %s unscreened; "
                "with actor_groups exactly the group actors %s may go "
                "unscreened" % (grain, unscreened, sorted(exempt)),
            )
        return
    if len(unscreened) != 1:
        raise EngineError(
            "initiative_missing",
            "grain %s initiative_screening leaves %s non-protagonist "
            "participants unscreened (%s); exactly one — the beat's main "
            "actor — may go unscreened"
            % (grain, len(unscreened), ", ".join(unscreened) or "none"),
        )


_STAND_DOWN_FIELDS = ("actor", "priced_channels")


def _stand_down_main_actor(beat, participants):
    """The beat's main actor, derived as the initiative gate derives it.

    The one non-protagonist not covered by initiative_screening. In a
    two-person segment there is no screening block and the sole
    non-protagonist is the main actor. None when the derivation is not
    unique.
    """
    if not participants:
        return None
    protagonist = participants[0]
    covered = set()
    block = beat.get("initiative_screening")
    if isinstance(block, list):
        for entry in block:
            if isinstance(entry, dict) and isinstance(entry.get("participant"), str):
                covered.add(entry["participant"])
    rest = [p for p in participants if p != protagonist and p not in covered]
    return rest[0] if len(rest) == 1 else None


def _validate_stand_down(beat, participants, grain):
    """Validate one grain's stand_down block (2026-12-07).

    A beat whose main actor does not act is legal only as an
    adjudication product: the record declares it with a stand_down
    block {actor, priced_channels} instead of candidate paths. The
    actor must be the beat's main actor, and priced_channels names at
    least one channel he priced, item by item. A stand-down record
    carries no adopted path; carrying both is contradictory. Every
    failure is beat_unadjudicated.
    """
    code = "beat_unadjudicated"
    what = "grain %s stand_down" % grain
    block = beat.get("stand_down")
    require_object(block, what, code=code)
    require_keys(block, _STAND_DOWN_FIELDS, what, code=code)
    actor = block.get("actor")
    main_actor = _stand_down_main_actor(beat, participants)
    if not isinstance(actor, str) or not actor.strip() or actor != main_actor:
        raise EngineError(
            code,
            "%s.actor must be the beat's main actor (%s); got %r"
            % (what, main_actor, actor),
        )
    channels = block.get("priced_channels")
    if (
        not isinstance(channels, list)
        or not channels
        or any(not isinstance(c, str) or not c.strip() for c in channels)
    ):
        raise EngineError(
            code,
            "%s.priced_channels must list at least one priced channel"
            % what,
        )
    if beat.get("adopted_path_id") is not None:
        raise EngineError(
            code,
            "grain %s carries both an adopted path and a stand_down; "
            "the two are contradictory" % grain,
        )
    paths = beat.get("paths")
    if isinstance(paths, list):
        for path in paths:
            if isinstance(path, dict) and path.get("adopted") is True:
                raise EngineError(
                    code,
                    "grain %s carries both an adopted path and a "
                    "stand_down; the two are contradictory" % grain,
                )


def _validate_initiative_entry(
    entry, participants, grain, currents, what, draw_for=None,
    escalated_actors=None, abc_ctx=None, segment_id=None
):
    pid = entry["participant"]
    rungs = entry["rungs"]
    require_list(rungs, "%s.rungs" % what, code="initiative_missing")
    if not rungs:
        raise EngineError(
            "initiative_missing",
            "%s.rungs is empty; the ladder starts at %s"
            % (what, INITIATIVE_RUNGS[0]),
        )
    if len(rungs) > len(INITIATIVE_RUNGS):
        raise EngineError(
            "beat_record_invalid",
            "%s.rungs has %s entries; the ladder has %s rungs"
            % (what, len(rungs), len(INITIATIVE_RUNGS)),
        )
    passed = []
    for j, rung in enumerate(rungs):
        rwhat = "%s.rungs[%s]" % (what, j)
        require_object(rung, rwhat, code="beat_record_invalid")
        require_keys(rung, _INITIATIVE_RUNG_FIELDS, rwhat, code="initiative_missing")
        name = rung["rung"]
        if name != INITIATIVE_RUNGS[j]:
            raise EngineError(
                "beat_record_invalid",
                "%s.rung must be %s; rungs are a prefix of the ladder %s"
                % (rwhat, INITIATIVE_RUNGS[j], "/".join(INITIATIVE_RUNGS)),
            )
        affected = rung["affected"]
        if not isinstance(affected, str) or affected not in participants:
            raise EngineError(
                "beat_record_invalid",
                "%s.affected %s is not a participant" % (rwhat, affected),
            )
        if affected == pid:
            raise EngineError(
                "beat_record_invalid",
                "%s.affected is the participant himself" % rwhat,
            )
        results = _initiative_rung_results(
            rung, pid, affected, grain, name, currents
        )
        draw = (
            draw_for("initiative:%s:%s" % (pid, name))
            if draw_for is not None
            else None
        )
        passed.append(
            _validate_initiative_pk(
                rung, pid, affected, results, grain, name, draw,
                abc_ctx=abc_ctx, segment_id=segment_id,
                protagonist=participants[0], currents=currents,
            )
        )
    adopted = entry["adopted_rung"]
    expected = INITIATIVE_RUNGS[0]
    for j, ok in enumerate(passed):
        if ok:
            expected = INITIATIVE_RUNGS[j]
    if not isinstance(adopted, str) or adopted != expected:
        raise EngineError(
            "initiative_adoption_mismatch",
            "%s.adopted_rung is %s; the adjudication adopts %s — the "
            "highest passing rung, or %s when no rung passes"
            % (what, adopted, expected, INITIATIVE_RUNGS[0]),
        )
    if escalated_actors and pid not in escalated_actors and adopted in (
        "imitate_seen", "act_independently"
    ):
        raise EngineError(
            "initiative_cap_exceeded",
            "%s %s is not a diced executor; the actor's initiative caps at "
            "observe/approach/intervene_verbally and joining runs only through "
            "invitation (adopted %s)" % (what, pid, adopted),
        )
    note = entry.get("arbitration_note")
    if note is not None and (not isinstance(note, str) or not note.strip()):
        raise EngineError(
            "beat_record_invalid", "%s.arbitration_note is empty" % what
        )


def _initiative_rung_results(rung, pid, affected, grain, rung_name, currents):
    """Ledger results for one initiative rung's two parties.

    Mirrors tendency screening: the initiator's own row carries no pair
    terms (self-initiated); the affected party's row prices pair terms
    against the initiator. The willingness total is recomputed, never
    stored.
    """
    scores = rung["scores"]
    what = "grain %s initiative %s rung %s scores" % (grain, pid, rung_name)
    require_object(scores, what, code="beat_record_invalid")
    parties = (pid, affected)
    unknown = [key for key in scores if key not in parties]
    if unknown:
        raise EngineError(
            "beat_record_invalid",
            "%s names non-parties: %s" % (what, ", ".join(unknown)),
        )
    out = {}
    for party in parties:
        if party not in scores:
            raise EngineError(
                "initiative_missing", "%s missing %s" % (what, party)
            )
        row = scores[party]
        row_what = "%s.%s" % (what, party)
        require_object(row, row_what, code="beat_record_invalid")
        if "score" in row or "willingness" in row:
            raise EngineError(
                "initiative_score_mismatch",
                "%s must not carry a hand-written willingness; the total "
                "is recomputed from the ledger" % row_what,
            )
        require_keys(row, _SCORE_FIELDS, row_what, code="initiative_missing")
        base = require_base_attitude(
            row["base_attitude"], "%s.base_attitude" % row_what, "beat_record_invalid"
        )
        require_citations(
            row["citations"], "%s.citations" % row_what, "beat_record_invalid"
        )
        intimate = _score_bool(row, "intimate", row_what)
        in_progress = _score_bool(row, "in_progress", row_what)
        task_or_remedy = _score_bool(row, "task_or_remedy", row_what)
        if party == pid:
            obedience = None
            intimacy = None
        else:
            cell = pair_cell(currents, party, pid) or {}
            obedience = cell.get("obedience", 0)
            intimacy = cell.get("intimacy", 0)
        out[party] = ledger(
            base_attitude=base,
            personal=_personal_row(currents, party),
            obedience=obedience,
            intimacy=intimacy,
            intimate=intimate,
            in_progress=in_progress,
            task_or_remedy=task_or_remedy,
        )
    return out


def _validate_initiative_pk(rung, pid, affected, results, grain, rung_name, draw=None,
                            abc_ctx=None, segment_id=None, protagonist=None,
                            currents=None):
    """Return True when the rung passes. Two-party Q34: every
    non-passer duels every passer; a non-passer blocks only by winning
    all of their duels (a non-passer with no passer to duel has won
    them all). A tie is not a win."""
    pk = rung["pk"]
    what = "grain %s initiative %s rung %s pk" % (grain, pid, rung_name)
    require_list(pk, what, code="beat_record_invalid")
    parties = [pid, affected]
    non_passers = [p for p in parties if not results[p]["passed"]]
    passers = [p for p in parties if results[p]["passed"]]
    protagonist_won = None
    if affected == protagonist:
        protagonist_won = _contest_protagonist_won(
            abc_ctx, segment_id, grain, protagonist, pid,
            currents, rung.get("scores"),
        )
    expected = [
        (non, passer) for non in non_passers for passer in passers
        if not (protagonist_won is not None and protagonist in (non, passer))
    ]
    if len(pk) != len(expected):
        raise EngineError(
            "initiative_score_mismatch",
            "%s has %s records, expected %s" % (what, len(pk), len(expected)),
        )
    seen = {}
    expected_set = set(expected)
    for i, rec in enumerate(pk):
        rec_what = "%s[%s]" % (what, i)
        require_object(rec, rec_what, code="beat_record_invalid")
        require_keys(rec, _PK_FIELDS, rec_what, code="initiative_missing")
        non = rec["non_passer"]
        passer = rec["passer"]
        if not isinstance(non, str) or not isinstance(passer, str):
            raise EngineError(
                "beat_record_invalid",
                "%s non_passer and passer must be strings" % rec_what,
            )
        pair = (non, passer)
        if pair not in expected_set:
            raise EngineError(
                "beat_record_invalid",
                "%s pair (%s, %s) is not a non-passer/passer pair"
                % (rec_what, non, passer),
            )
        if pair in seen:
            raise EngineError(
                "beat_record_invalid",
                "%s duplicate pair (%s, %s)" % (rec_what, non, passer),
            )
        roll_non = rec["roll_non_passer"]
        roll_passer = rec["roll_passer"]
        if draw is not None:
            expected_rolls = draw(
                non, passer, results[non]["die_cap"], results[passer]["die_cap"]
            )
            if (roll_non, roll_passer) != expected_rolls:
                raise EngineError(
                    "initiative_score_mismatch",
                    "%s rolls do not match the program draw" % rec_what,
                )
        else:
            for value, cap, label in (
                (roll_non, results[non]["die_cap"], "roll_non_passer"),
                (roll_passer, results[passer]["die_cap"], "roll_passer"),
            ):
                if (
                    not _is_strict_int(cap)
                    or cap < 1
                    or not _is_strict_int(value)
                    or value < 1
                    or value > cap
                ):
                    raise EngineError(
                        "initiative_score_mismatch",
                        "%s.%s must be an integer in 1..%s" % (rec_what, label, cap),
                    )
        won = rec["non_passer_won"]
        if type(won) is not bool:
            raise EngineError(
                "beat_record_invalid",
                "%s.non_passer_won must be a boolean" % rec_what,
            )
        if won is not (roll_non > roll_passer):
            raise EngineError(
                "initiative_score_mismatch",
                "%s.non_passer_won does not match the rolls" % rec_what,
            )
        seen[pair] = won
    duelists = [
        non for non in non_passers
        if not passers or any((non, p) in seen for p in passers)
    ]
    return not _pk_blocked(duelists, passers, seen) and protagonist_won is not True


def _check_roll(value, cap, what):
    if not _is_strict_int(cap) or cap < 1 or not _is_strict_int(value) or value < 1 or value > cap:
        raise EngineError(
            "beat_record_invalid",
            "%s must be an integer in 1..%s" % (what, cap),
        )


def _validate_adoption(beat, paths, passed, grain):
    first = None
    for i, ok in enumerate(passed):
        if ok:
            first = i
            break
    for i, path in enumerate(paths):
        path_id = path["path_id"]
        adopted = path["adopted"]
        mandatory = path["mandatory_goal"]
        if type(adopted) is not bool or type(mandatory) is not bool:
            raise EngineError(
                "beat_record_invalid",
                "grain %s path %s adopted and mandatory_goal must be booleans"
                % (grain, path_id),
            )
        expect = first is not None and i == first
        if adopted is not expect:
            if adopted and first is not None and i > first:
                raise EngineError(
                    "beat_record_invalid",
                    "grain %s path %s marked adopted after an earlier passing path"
                    % (grain, path_id),
                )
            raise EngineError(
                "beat_record_invalid",
                "grain %s path %s adopted flag does not match the scores and pk"
                % (grain, path_id),
            )
        if mandatory is not expect:
            if expect:
                raise EngineError(
                    "beat_record_invalid",
                    "grain %s path %s is adopted but mandatory_goal is false"
                    % (grain, path_id),
                )
            raise EngineError(
                "beat_record_invalid",
                "grain %s path %s mandatory_goal is set on a path that was not adopted"
                % (grain, path_id),
            )
    adopted_id = beat["adopted_path_id"]
    if first is None:
        if adopted_id is not None:
            raise EngineError(
                "beat_record_invalid",
                "grain %s adopted_path_id must be null when every path fails" % grain,
            )
        return
    if adopted_id != paths[first]["path_id"]:
        raise EngineError(
            "beat_record_invalid",
            "grain %s adopted_path_id does not name the first passing path" % grain,
        )


# Appointment fulfilment (Addendum 4). New judgements use fulfilment_status.
# A legacy boolean `fulfilled: true` is not this enum; a string in `fulfilled`
# is a note, not a fulfilled claim.
FULFILMENT_STATUSES = ("pending", "fulfilled", "unfulfilled", "void")
REVIEW_VERDICTS = ("met", "not_met", "not_applicable")
REVIEW_OVERALLS = ("fulfilled", "unfulfilled")
_CRITERION_FIELDS = ("verbatim", "segments", "source_segment", "parties")
_REVIEW_FIELDS = ("appointment_id", "per_segment", "overall")
_REVIEW_ROW_FIELDS = ("seg_no", "verdict", "evidence_ref")
# <segment_id>:<step_no>, step_no is 1-based with no leading zero.
_EVIDENCE_REF = re.compile(r"^([^:\s]+):([1-9][0-9]*)$")


def appointment_ref_key(entry, index):
    """Reference key for an appointments entry.

    `index` is 0-based. An entry with a non-empty string `id` uses that id.
    Otherwise the key is the positional `appt-<n>` (n = index + 1). The same
    rule is used by close updates, fulfilment reviews, and verify findings.
    """
    if isinstance(entry, dict):
        value = entry.get("id")
        if isinstance(value, str) and value.strip():
            return value
    return "appt-%d" % (index + 1)


def entry_claims_fulfilled(entry):
    """True when the stored entry is a fulfilled claim.

    `fulfilment_status == "fulfilled"` is the new claim. Stock data uses
    JSON boolean `fulfilled: true`. Any other `fulfilled` value, including
    a string note, is not a claim.
    """
    if not isinstance(entry, dict):
        return False
    if entry.get("fulfilment_status") == "fulfilled":
        return True
    return entry.get("fulfilled") is True


def validate_appointments(obj, code="invalid_appointments"):
    """Shape-check an appointments document. Does not write.

    `criterion` and `fulfilment_status` are optional so stock entries still
    load. When present they are checked in full. A fulfilled claim without
    a criterion is not rejected here; the close gate and verify own that.
    `fulfilment_review`, when present, is the retroactive-review marker
    shape only. Coverage and evidence are verify's.
    """
    require_object(obj, "appointments.json", code=code)
    entries = require_list(obj.get("appointments"), "appointments", code=code)
    seen = []
    for i, entry in enumerate(entries):
        validate_appointment_entry(entry, i, code)
        key = appointment_ref_key(entry, i)
        if key in seen:
            raise EngineError(code, "duplicate appointment key %s" % key)
        seen.append(key)
    return True


def validate_appointment_entry(entry, index, code="invalid_appointments"):
    what = "appointments[%s]" % index
    require_object(entry, what, code=code)
    if "id" in entry:
        _require_nonempty_str(entry["id"], "%s.id" % what, code)
    if "fulfilment_status" in entry:
        status = entry["fulfilment_status"]
        if status not in FULFILMENT_STATUSES:
            raise EngineError(
                code,
                "%s.fulfilment_status must be one of %s"
                % (what, ", ".join(FULFILMENT_STATUSES)),
            )
    if "criterion" in entry:
        validate_criterion(entry["criterion"], "%s.criterion" % what, code)
    if "fulfilment_review" in entry:
        _validate_fulfilment_review_markers(
            entry["fulfilment_review"], "%s.fulfilment_review" % what, code
        )
    return True


def _validate_fulfilment_review_markers(review, what, code):
    """Marker shape of an entry-level retroactive review.

    Evidence and per-segment coverage are checked by verify, which has
    the dataset paths. `appointment_id` is not compared with the entry's
    reference key: a mismatch is a verify finding, not a write error.
    """
    require_object(review, what, code=code)
    if review.get("retroactive") is not True:
        raise EngineError(code, "%s.retroactive must be true" % what)
    _require_nonempty_str(review.get("reviewed_at"), "%s.reviewed_at" % what, code)
    _require_nonempty_str(review.get("review_basis"), "%s.review_basis" % what, code)
    _require_nonempty_str(
        review.get("appointment_id"), "%s.appointment_id" % what, code
    )
    return True


def validate_criterion(criterion, what, code="invalid_appointments"):
    """`seg_no` must be 1, 2, 3, ... in list order. Text must be non-empty."""
    require_object(criterion, what, code=code)
    require_keys(criterion, _CRITERION_FIELDS, what, code=code)
    _require_nonempty_str(criterion["verbatim"], "%s.verbatim" % what, code)
    _require_nonempty_str(
        criterion["source_segment"], "%s.source_segment" % what, code
    )
    segments = require_list(criterion["segments"], "%s.segments" % what, code=code)
    if len(segments) == 0:
        raise EngineError(code, "%s.segments is empty" % what)
    for i, seg in enumerate(segments):
        sw = "%s.segments[%s]" % (what, i)
        require_object(seg, sw, code=code)
        require_keys(seg, ("seg_no", "text"), sw, code=code)
        expect = i + 1
        if type(seg["seg_no"]) is not int or seg["seg_no"] != expect:
            raise EngineError(
                code,
                "%s.seg_no must be %s (continuous from 1)" % (sw, expect),
            )
        _require_nonempty_str(seg["text"], "%s.text" % sw, code)
    parties = require_list(criterion["parties"], "%s.parties" % what, code=code)
    for i, party in enumerate(parties):
        _require_nonempty_str(party, "%s.parties[%s]" % (what, i), code)
    return True


def resolve_evidence_step(ref, steps_by_segment):
    """Return the step object named by `<segment_id>:<step_no>`, or None.

    `step_no` is the 1-based index into that segment's `steps` list.
    `steps_by_segment` maps segment id to that list. The caller puts the
    open segment's steps and archived segments' steps in the map.
    """
    if not isinstance(ref, str) or not isinstance(steps_by_segment, dict):
        return None
    match = _EVIDENCE_REF.match(ref)
    if not match:
        return None
    steps = steps_by_segment.get(match.group(1))
    if not isinstance(steps, list):
        return None
    index = int(match.group(2)) - 1
    if index < 0 or index >= len(steps):
        return None
    step = steps[index]
    if not isinstance(step, dict):
        return None
    return step


def derived_review_overall(verdicts):
    """fulfilled iff every verdict is met or not_applicable and one is met."""
    if (
        verdicts
        and all(v in ("met", "not_applicable") for v in verdicts)
        and any(v == "met" for v in verdicts)
    ):
        return "fulfilled"
    return "unfulfilled"


def validate_fulfilment_gate(marked, reviews, steps_by_segment):
    """Close gate. `marked` is a list of (ref_key, entry) this close fulfils.

    An empty `marked` list skips the gate, including when other entries are
    already fulfilled. Raises `fulfilment_gate_failed` and does not write.
    """
    code = "fulfilment_gate_failed"
    if not marked:
        return True
    by_id = _index_marked_reviews(reviews, [key for key, _entry in marked], code)
    for key, entry in marked:
        if not isinstance(entry, dict) or entry.get("fulfilment_status") != "fulfilled":
            raise EngineError(
                code,
                "appointment %s must set fulfilment_status to fulfilled" % key,
            )
        if "criterion" not in entry:
            raise EngineError(code, "appointment %s has no criterion" % key)
        validate_criterion(entry["criterion"], "appointment %s criterion" % key, code)
        review = by_id.get(key)
        if review is None:
            raise EngineError(
                code, "appointment %s has no fulfilment review" % key
            )
        _validate_one_review(key, entry["criterion"], review, steps_by_segment, code)
    return True


def _index_marked_reviews(reviews, marked_keys, code):
    if not isinstance(reviews, list):
        raise EngineError(code, "closing.fulfilment_reviews must be a list")
    wanted = set(marked_keys)
    found = {}
    for rev in reviews:
        if not isinstance(rev, dict):
            continue
        aid = rev.get("appointment_id")
        if not isinstance(aid, str) or aid not in wanted:
            continue
        if aid in found:
            raise EngineError(code, "duplicate fulfilment review for %s" % aid)
        found[aid] = rev
    return found


def _validate_one_review(key, criterion, review, steps_by_segment, code):
    what = "fulfilment review %s" % key
    require_keys(review, _REVIEW_FIELDS, what, code=code)
    per = require_list(review["per_segment"], "%s.per_segment" % what, code=code)
    expected = [seg["seg_no"] for seg in criterion["segments"]]
    rows = []
    got = []
    for i, row in enumerate(per):
        rwhat = "%s.per_segment[%s]" % (what, i)
        require_object(row, rwhat, code=code)
        require_keys(row, _REVIEW_ROW_FIELDS, rwhat, code=code)
        seg_no = row["seg_no"]
        if type(seg_no) is not int:
            raise EngineError(code, "%s.seg_no must be an integer" % rwhat)
        if row["verdict"] not in REVIEW_VERDICTS:
            raise EngineError(
                code,
                "%s.verdict must be met, not_met, or not_applicable" % rwhat,
            )
        _require_nonempty_str(row["evidence_ref"], "%s.evidence_ref" % rwhat, code)
        if seg_no in got:
            raise EngineError(code, "%s repeats seg_no %s" % (what, seg_no))
        got.append(seg_no)
        rows.append(row)
    if len(got) != len(expected) or set(got) != set(expected):
        raise EngineError(
            code,
            "%s per_segment must cover seg_no %s and no others" % (what, expected),
        )
    by_seg = {row["seg_no"]: row for row in rows}
    verdicts = [by_seg[n]["verdict"] for n in expected]
    derived = derived_review_overall(verdicts)
    overall = review["overall"]
    if overall not in REVIEW_OVERALLS:
        raise EngineError(
            code, "%s.overall must be fulfilled or unfulfilled" % what
        )
    if overall != derived:
        raise EngineError(
            code,
            "%s overall is %s but per-segment verdicts derive %s"
            % (what, overall, derived),
        )
    if overall != "fulfilled":
        raise EngineError(
            code,
            "%s does not support marking the appointment fulfilled" % what,
        )
    for n in expected:
        row = by_seg[n]
        if row["verdict"] != "met":
            continue
        if resolve_evidence_step(row["evidence_ref"], steps_by_segment) is None:
            raise EngineError(
                code,
                "%s evidence_ref %s does not resolve" % (what, row["evidence_ref"]),
            )


# --- perturbations (Q14 / audit S4) ---


PERTURBATION_SOURCES = (
    "user_message",
    "seed_trigger",
    "story_event",
    "node_timer",
)
PERTURBATION_STATUSES = ("pending", "applied", "dismissed")
PERTURBATION_DOC_KEYS = ("version", "queue")
PERTURBATION_ENTRY_KEYS = (
    "id",
    "arrived_at",
    "source",
    "summary",
    "affects_segments",
    "boundary_time",
    "status",
    "applied_in_rescript",
    "dismissed_reason",
)
# Optional keys an applied entry may carry (v1.82): how its rescript
# was submitted. Absent means the rescript was a full document.
PERTURBATION_ENTRY_OPTIONAL_KEYS = ("rescript_mode", "keep_through_step_index", "kind")
# v1.91: a perturbation is classified before it re-plans the axis —
# user_task (an escalated instruction, carried by a basis.task record),
# perturbation_scene (scene change only; re-hang pools and re-judge
# ignition, never upgrades by itself), or other.
PERTURBATION_KINDS = ("user_task", "perturbation_scene", "other")
PERTURBATION_INPUT_KEYS = (
    "arrived_at",
    "source",
    "summary",
    "affects_segments",
    "boundary_time",
)
CURRENT_SEGMENT_TOKEN = "current"


def parse_iso8601(value):
    """Return an aware datetime, or None when value is not ISO-8601.

    A trailing Z is UTC. A timestamp with no offset is read as UTC so it
    can be compared with an offset timestamp. The comparison is of instants.
    """
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    if not is_iso8601(text):
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def canonical_json(value):
    """Canonical JSON token. Key order does not change the token."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def step_content_token(step):
    """Canonical JSON for one step. Key order does not change the token."""
    return canonical_json(step)


def step_is_before_boundary(step, boundary):
    """True when the step is not provably at or after boundary.

    `boundary` is an aware datetime. A step is after the boundary only when
    it is an object whose `start` is ISO-8601 and that instant is >= boundary.
    Anything else is locked: a missing or non-ISO start cannot be shown to
    fall after the boundary.
    """
    if not isinstance(step, dict):
        return True
    start = parse_iso8601(step.get("start"))
    if start is None:
        return True
    return start < boundary


def validate_rescript_boundary(current_steps, rescript_steps, boundary_time):
    """Reject a rescript that changes a step before boundary_time.

    Steps are aligned by index. A step before the boundary in either script
    must be present at that index in both scripts and must have the same
    content token. Error code: `rescript_boundary_violation`.
    """
    code = "rescript_boundary_violation"
    boundary = parse_iso8601(boundary_time)
    if boundary is None:
        raise EngineError("invalid_perturbation", "boundary_time is not ISO-8601")
    if not isinstance(rescript_steps, list):
        raise EngineError("invalid_rescript", "rescript steps must be a list")
    if not isinstance(current_steps, list):
        current_steps = []
    width = max(len(current_steps), len(rescript_steps))
    for index in range(width):
        has_current = index < len(current_steps)
        has_rescript = index < len(rescript_steps)
        current_step = current_steps[index] if has_current else None
        rescript_step = rescript_steps[index] if has_rescript else None
        current_before = has_current and step_is_before_boundary(current_step, boundary)
        rescript_before = has_rescript and step_is_before_boundary(rescript_step, boundary)
        if not current_before and not rescript_before:
            continue
        if (
            not has_current
            or not has_rescript
            or step_content_token(current_step) != step_content_token(rescript_step)
        ):
            raise EngineError(
                code,
                "step %s is before %s and does not match the open segment"
                % (index, boundary_time),
            )
    return True


def day_segment_ends_by_boundary(segment, boundary):
    """True when the segment is completely at or before `boundary`.

    Locked only when `end` is ISO-8601 and that instant is <= boundary.
    A clock-only end such as ``07:30`` is not ISO-8601, so it is not locked:
    it cannot be shown to fall at or before the boundary. Instants compare
    the same way as step starts (`parse_iso8601`).
    """
    if not isinstance(segment, dict):
        return False
    end = parse_iso8601(segment.get("end"))
    if end is None:
        return False
    return end <= boundary


def _index_day_segments(segments, label, code):
    """Map segment id → segment. Ids must be unique non-empty strings."""
    index = {}
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            raise EngineError(code, "%s segments[%s] must be an object" % (label, i))
        sid = seg.get("id")
        if not isinstance(sid, str) or not sid.strip():
            raise EngineError(
                code, "%s segments[%s].id must be a non-empty string" % (label, i)
            )
        if sid in index:
            raise EngineError(code, "duplicate day segment id %s" % sid)
        index[sid] = seg
    return index


def validate_rescript_day(current_day, revised_day, boundary_time):
    """Reject a replacement day that rewrites a segment already over.

    A segment whose `end` is ISO-8601 and <= `boundary_time` is locked.
    Locked segments are aligned by `id`, not by list index. Each locked
    segment in the current day must still be in the revised day, and each
    locked segment in the revised day must already be in the current day,
    and the canonical JSON of the two objects must match. Segments that
    do not end by the boundary may be added, removed, or edited.

    The revised day must carry top-level `rescript_notes`, a non-empty
    string. The engine does not parse that prose. Missing, non-string, or
    whitespace-only notes are `rescript_notes_missing`. A locked-segment
    mismatch is `rescript_boundary_violation` and is reported before the
    notes check. Shape failures use `missing_fields`, the day import code.
    """
    code = "rescript_boundary_violation"
    boundary = parse_iso8601(boundary_time)
    if boundary is None:
        raise EngineError("invalid_perturbation", "boundary_time is not ISO-8601")
    require_object(current_day, "day.json", code="missing_fields")
    current_segments = require_list(
        current_day.get("segments"), "day.json segments", code="missing_fields"
    )
    require_object(revised_day, "day.json", code="missing_fields")
    require_keys(revised_day, DAY_FIELDS, "day.json", code="missing_fields")
    _validate_day(revised_day)
    revised_segments = revised_day.get("segments")
    current_by_id = _index_day_segments(current_segments, "current day", code)
    revised_by_id = _index_day_segments(revised_segments, "revised day", code)
    for sid, seg in current_by_id.items():
        if not day_segment_ends_by_boundary(seg, boundary):
            continue
        revised = revised_by_id.get(sid)
        if revised is None or canonical_json(revised) != canonical_json(seg):
            raise EngineError(
                code,
                "day segment %s ends at or before %s and does not match the current day"
                % (sid, boundary_time),
            )
    for sid, seg in revised_by_id.items():
        if not day_segment_ends_by_boundary(seg, boundary):
            continue
        current = current_by_id.get(sid)
        if current is None or canonical_json(current) != canonical_json(seg):
            raise EngineError(
                code,
                "day segment %s ends at or before %s and does not match the current day"
                % (sid, boundary_time),
            )
    notes = revised_day.get("rescript_notes")
    if not isinstance(notes, str) or not notes.strip():
        raise EngineError(
            "rescript_notes_missing",
            "revised day requires a non-empty rescript_notes string",
        )
    return True


def _index_appointments_by_key(doc):
    """Map reference key → entry. The first entry keeps a duplicate key.

    A missing or mis-shaped document indexes as empty, so every revised
    fulfilled entry is treated as new. `validate_appointments` already
    rejects duplicate keys on the revised file.
    """
    index = {}
    if not isinstance(doc, dict):
        return index
    entries = doc.get("appointments")
    if not isinstance(entries, list):
        return index
    for i, entry in enumerate(entries):
        key = appointment_ref_key(entry, i)
        if key not in index:
            index[key] = entry
    return index


def _fulfilment_status_value(entry):
    """The `fulfilment_status` string, or None when the entry has none.

    None is not `fulfilled`. A non-string value is not `fulfilled` either.
    The revised file has already been enum-checked by the time this is
    used to decide the change surface.
    """
    if not isinstance(entry, dict):
        return None
    status = entry.get("fulfilment_status")
    if isinstance(status, str):
        return status
    return None


def _criterion_token(entry):
    """Canonical JSON of `criterion`, or None when the key is absent.

    Key order does not count as a change. A missing key is not the same
    token as a present value.
    """
    if not isinstance(entry, dict) or "criterion" not in entry:
        return None
    return canonical_json(entry["criterion"])


def appointment_on_fulfilment_surface(current_entry, revised_entry):
    """True when `perturb apply` must run the fulfilment gate on this entry.

    `current_entry` is the appointments entry with the same reference key,
    or None when that key is new. The surface is incremental:
    - `fulfilment_status` moves from anything other than `fulfilled` to
      `fulfilled`, or
    - `criterion` is added, removed, or its canonical JSON changes, and
      the revised `fulfilment_status` is `fulfilled`.
    An entry whose status and criterion are both unchanged is not on the
    surface, including a legacy fulfilled entry with no criterion.
    """
    revised_status = _fulfilment_status_value(revised_entry)
    current_status = _fulfilment_status_value(current_entry)
    became_fulfilled = (
        revised_status == "fulfilled" and current_status != "fulfilled"
    )
    criterion_changed = _criterion_token(current_entry) != _criterion_token(
        revised_entry
    )
    return became_fulfilled or (
        criterion_changed and revised_status == "fulfilled"
    )


def validate_rescript_appointments(obj, current=None):
    """Shape-check a replacement appointments file for `perturb apply`.

    `fulfilment_status`, when present, must be one of `FULFILMENT_STATUSES`
    on every entry. Any other value is `invalid_fulfilment_status`
    (not `invalid_appointments`). The rest of the document uses
    `validate_appointments`.

    Returns `(ref_key, entry)` for revised entries on the fulfilment
    change surface relative to `current` (the appointments document
    already on disk). Entries whose `fulfilment_status` and `criterion`
    are unchanged are omitted, including a legacy fulfilled entry with
    no criterion and no review. This does not run the fulfilment gate:
    apply carries no review, so the caller does, and only for this list.
    """
    if isinstance(obj, dict):
        entries = obj.get("appointments")
        if isinstance(entries, list):
            for i, entry in enumerate(entries):
                if not isinstance(entry, dict) or "fulfilment_status" not in entry:
                    continue
                status = entry["fulfilment_status"]
                if status not in FULFILMENT_STATUSES:
                    raise EngineError(
                        "invalid_fulfilment_status",
                        "appointments[%s].fulfilment_status %r is not one of %s"
                        % (i, status, ", ".join(FULFILMENT_STATUSES)),
                    )
    validate_appointments(obj)
    current_by_key = _index_appointments_by_key(current)
    marked = []
    for i, entry in enumerate(obj["appointments"]):
        key = appointment_ref_key(entry, i)
        if appointment_on_fulfilment_surface(current_by_key.get(key), entry):
            marked.append((key, entry))
    return marked


def _require_iso(value, what, code):
    if not is_iso8601(value):
        raise EngineError(code, "%s must be an ISO-8601 string" % what)
    return value


def _require_plain_str(value, what, code):
    if not isinstance(value, str) or not value.strip():
        raise EngineError(code, "%s must be a non-empty string" % what)
    if value in (".", "..") or "/" in value or "\\" in value:
        raise EngineError(code, "%s must not be a path" % what)
    return value


def _validate_affects_segments(affects, what, code):
    items = require_list(affects, what, code=code)
    if len(items) == 0:
        raise EngineError(code, "%s is empty" % what)
    for i, item in enumerate(items):
        _require_plain_str(item, "%s[%s]" % (what, i), code)
    return items


def validate_perturbation_input(obj, code="invalid_perturbation"):
    """Shape of a `perturb add` payload. The engine assigns id and status."""
    require_object(obj, "perturbation", code=code)
    require_keys(obj, PERTURBATION_INPUT_KEYS, "perturbation", code=code)
    extra = sorted(
        k for k in obj if k not in PERTURBATION_INPUT_KEYS and k != "kind"
    )
    if extra:
        raise EngineError(
            code, "perturbation unexpected fields: %s" % ", ".join(extra)
        )
    _require_iso(obj["arrived_at"], "arrived_at", code)
    if obj["source"] not in PERTURBATION_SOURCES:
        raise EngineError(
            code,
            "source must be one of %s" % ", ".join(PERTURBATION_SOURCES),
        )
    if not isinstance(obj["summary"], str) or not obj["summary"].strip():
        raise EngineError(code, "summary must be a non-empty string")
    _validate_affects_segments(obj["affects_segments"], "affects_segments", code)
    _require_iso(obj["boundary_time"], "boundary_time", code)
    if obj.get("kind") is not None and obj["kind"] not in PERTURBATION_KINDS:
        raise EngineError(
            code,
            "kind must be one of %s" % ", ".join(PERTURBATION_KINDS),
        )
    return True


def validate_perturbation_entry(entry, what="perturbation", code="invalid_perturbation"):
    """One queue entry. Status decides which of the two result fields is set."""
    require_object(entry, what, code=code)
    require_keys(entry, PERTURBATION_ENTRY_KEYS, what, code=code)
    extra = sorted(
        k
        for k in entry
        if k not in PERTURBATION_ENTRY_KEYS
        and k not in PERTURBATION_ENTRY_OPTIONAL_KEYS
    )
    if extra:
        raise EngineError(code, "%s unexpected fields: %s" % (what, ", ".join(extra)))
    if "rescript_mode" in entry and entry["rescript_mode"] != "tail":
        raise EngineError(
            code, "%s.rescript_mode must be \"tail\" when present" % what
        )
    if entry.get("kind") is not None and entry["kind"] not in PERTURBATION_KINDS:
        raise EngineError(
            code,
            "%s.kind must be one of %s"
            % (what, ", ".join(PERTURBATION_KINDS)),
        )
    if "keep_through_step_index" in entry:
        keep = entry["keep_through_step_index"]
        if type(keep) is not int or keep < 0:
            raise EngineError(
                code, "%s.keep_through_step_index must be an int >= 0" % what
            )
    _require_plain_str(entry["id"], "%s.id" % what, code)
    _require_iso(entry["arrived_at"], "%s.arrived_at" % what, code)
    if entry["source"] not in PERTURBATION_SOURCES:
        raise EngineError(
            code,
            "%s.source must be one of %s" % (what, ", ".join(PERTURBATION_SOURCES)),
        )
    if not isinstance(entry["summary"], str) or not entry["summary"].strip():
        raise EngineError(code, "%s.summary must be a non-empty string" % what)
    _validate_affects_segments(
        entry["affects_segments"], "%s.affects_segments" % what, code
    )
    _require_iso(entry["boundary_time"], "%s.boundary_time" % what, code)
    status = entry["status"]
    if status not in PERTURBATION_STATUSES:
        raise EngineError(
            code,
            "%s.status must be pending, applied, or dismissed" % what,
        )
    applied = entry["applied_in_rescript"]
    reason = entry["dismissed_reason"]
    if status == "applied":
        if not isinstance(applied, str) or not applied.strip():
            raise EngineError(
                code, "%s.applied_in_rescript required when status is applied" % what
            )
        if reason is not None:
            raise EngineError(
                code, "%s.dismissed_reason must be null when status is applied" % what
            )
    elif status == "dismissed":
        if not isinstance(reason, str) or not reason.strip():
            raise EngineError(
                code, "%s.dismissed_reason required when status is dismissed" % what
            )
        if applied is not None:
            raise EngineError(
                code,
                "%s.applied_in_rescript must be null when status is dismissed" % what,
            )
    else:
        if applied is not None or reason is not None:
            raise EngineError(
                code,
                "%s pending entry must have null applied_in_rescript and dismissed_reason"
                % what,
            )
    return True


def validate_perturbations_document(doc, code="invalid_perturbation"):
    """Full `<datadir>/perturbations.json`. Raises before a bad document is written."""
    require_object(doc, "perturbations.json", code=code)
    require_keys(doc, PERTURBATION_DOC_KEYS, "perturbations.json", code=code)
    extra = sorted(k for k in doc if k not in PERTURBATION_DOC_KEYS)
    if extra:
        raise EngineError(
            code, "perturbations.json unexpected fields: %s" % ", ".join(extra)
        )
    version = doc["version"]
    if type(version) is not int or version < 0:
        raise EngineError(code, "perturbations.json version must be an int >= 0")
    queue = require_list(doc["queue"], "perturbations.json queue", code=code)
    seen = []
    for i, entry in enumerate(queue):
        validate_perturbation_entry(entry, "queue[%s]" % i, code=code)
        if entry["id"] in seen:
            raise EngineError(code, "duplicate perturbation id %s" % entry["id"])
        seen.append(entry["id"])
    return True


# Q36 constraint field (Addendum 7). A legacy prose object has none of
# these keys and is not validated. An object that carries any of them is
# the new shape and is checked in full.
LOSS_OF_CONTROL_LEVELS = (
    "deniable",
    "anomaly_registered",
    "interruption_and_repair",
    "full_discovery",
)
_CONSTRAINT_FIELD_KEYS = (
    "spaces",
    "witness_derivations",
    "loss_of_control_levels",
)
_SPACE_FIELDS = (
    "space_id",
    "name",
    "acoustics",
    "light",
    "sightlines",
    "possible_arrivers",
    "restorable_disguise",
    "no_disguise_reason",
    "exposure_timer",
    "return_to_deniable_min",
)
_WITNESS_FIELDS = (
    "character_id",
    "presence_mode",
    "perception_range",
    "inference_chain",
    "reaction_repertoire",
    "suspicion_memory_ref",
)
_LOSS_LEVEL_FIELDS = ("level", "price")
_OUTCOME_FIELDS = ("landed_level", "landing_ref", "carryover_refs")
# <character_id>:<kind> or <character_id>:<kind>:<rest>
_CHARACTER_ARCHIVE_REF = re.compile(r"^([^:\s]+):([^:\s]+)(?::(.*))?$")


def constraint_field_attempts_new_shape(field):
    """True when `field` uses any new-shape key and must be validated."""
    return isinstance(field, dict) and any(key in field for key in _CONSTRAINT_FIELD_KEYS)


def constraint_field_is_new_shape(field):
    """True when close must require `constraint_outcome`.

    The marker is `loss_of_control_levels`. A legacy prose object does not
    have that key. A partial object that has the key still counts; the
    write path rejects it before it can be stored as a successful field.
    """
    return isinstance(field, dict) and "loss_of_control_levels" in field


def lookup_present(basis, segment=None):
    """Return (found, value) for the present roster.

    `basis.present` wins over `segment.present`. `found` is false when
    neither object has the key. The engine does not infer a roster from
    `participants`.
    """
    for source in (basis, segment):
        if isinstance(source, dict) and "present" in source:
            return True, source.get("present")
    return False, None


def validate_basis_constraint_field(basis, segment=None, code="invalid_constraint_field"):
    """Write-path check. No-op when `constraint_field` is absent.

    A dict that has none of the new-shape keys is legacy prose. It is
    left alone so an older basis can still be rewritten. Null, a non-object,
    and any object that uses a new-shape key are checked in full.
    """
    if not isinstance(basis, dict) or "constraint_field" not in basis:
        return True
    field = basis.get("constraint_field")
    if isinstance(field, dict) and not constraint_field_attempts_new_shape(field):
        return True
    found, present = lookup_present(basis, segment)
    return validate_constraint_field(
        field, present=present, enforce_coverage=found, code=code
    )


def validate_constraint_field(
    field, present=None, enforce_coverage=False, code="invalid_constraint_field"
):
    """Shape-check one new-shape `basis.constraint_field`.

    When `enforce_coverage` is true, `present` is the roster and every id
    in it must appear in `witness_derivations`. When it is false, only the
    listed entries are checked.
    """
    require_object(field, "basis.constraint_field", code=code)
    require_keys(field, _CONSTRAINT_FIELD_KEYS, "basis.constraint_field", code=code)
    _validate_constraint_spaces(field["spaces"], code)
    witnesses = _validate_witness_derivations(field["witness_derivations"], code)
    _validate_loss_levels(field["loss_of_control_levels"])
    if enforce_coverage:
        _validate_witness_coverage(witnesses, present, code)
    return True


def _validate_constraint_spaces(spaces, code):
    rows = require_list(spaces, "basis.constraint_field.spaces", code=code)
    for i, space in enumerate(rows):
        what = "basis.constraint_field.spaces[%s]" % i
        require_object(space, what, code=code)
        require_keys(space, _SPACE_FIELDS, what, code=code)
        _require_nonempty_str(space["space_id"], "%s.space_id" % what, code)
        _require_nonempty_str(space["name"], "%s.name" % what, code)
        _require_nonempty_str(space["acoustics"], "%s.acoustics" % what, code)
        _require_nonempty_str(space["light"], "%s.light" % what, code)
        _require_nonempty_str(space["sightlines"], "%s.sightlines" % what, code)
        arrivers = require_list(
            space["possible_arrivers"], "%s.possible_arrivers" % what, code=code
        )
        for j, arriver in enumerate(arrivers):
            _require_nonempty_str(
                arriver, "%s.possible_arrivers[%s]" % (what, j), code
            )
        disguise = space["restorable_disguise"]
        reason = space["no_disguise_reason"]
        if disguise is None:
            _require_nonempty_str(
                reason, "%s.no_disguise_reason" % what, code
            )
        elif not isinstance(disguise, str) or not disguise.strip():
            raise EngineError(
                code,
                "%s.restorable_disguise must be a non-empty string or null" % what,
            )
        elif reason is not None and not isinstance(reason, str):
            raise EngineError(
                code,
                "%s.no_disguise_reason must be a string or null" % what,
            )
        _require_nonempty_str(space["exposure_timer"], "%s.exposure_timer" % what, code)
        minutes = space["return_to_deniable_min"]
        if type(minutes) is not int:
            raise EngineError(
                code, "%s.return_to_deniable_min must be an int" % what
            )
    return True


def _validate_string_list(value, what, code):
    rows = require_list(value, what, code=code)
    if len(rows) == 0:
        raise EngineError(code, "%s must be a non-empty list" % what)
    for i, item in enumerate(rows):
        _require_nonempty_str(item, "%s[%s]" % (what, i), code)
    return rows


def _validate_witness_derivations(rows, code):
    items = require_list(
        rows, "basis.constraint_field.witness_derivations", code=code
    )
    seen = []
    for i, row in enumerate(items):
        what = "basis.constraint_field.witness_derivations[%s]" % i
        require_object(row, what, code=code)
        require_keys(row, _WITNESS_FIELDS, what, code=code)
        cid = _require_nonempty_str(row["character_id"], "%s.character_id" % what, code)
        if cid in seen:
            raise EngineError(
                code, "duplicate witness_derivations character_id %s" % cid
            )
        seen.append(cid)
        _require_nonempty_str(
            row["presence_mode"], "%s.presence_mode" % what, code
        )
        _require_nonempty_str(
            row["perception_range"], "%s.perception_range" % what, code
        )
        _validate_string_list(
            row["inference_chain"], "%s.inference_chain" % what, code
        )
        _validate_string_list(
            row["reaction_repertoire"], "%s.reaction_repertoire" % what, code
        )
        _require_nonempty_str(
            row["suspicion_memory_ref"], "%s.suspicion_memory_ref" % what, code
        )
    return seen


def _validate_witness_coverage(witness_ids, present, code):
    if not isinstance(present, list):
        raise EngineError(code, "present must be a list of character ids")
    roster = []
    for i, cid in enumerate(present):
        text = _require_nonempty_str(cid, "present[%s]" % i, code)
        if text not in roster:
            roster.append(text)
    missing = [cid for cid in roster if cid not in witness_ids]
    if missing:
        raise EngineError(
            code,
            "witness_derivations missing present character(s): %s"
            % ", ".join(missing),
        )
    return True


def _validate_loss_levels(levels):
    """Exactly the four levels, one each. Any other set is incomplete."""
    code = "loss_levels_incomplete"
    if not isinstance(levels, list):
        raise EngineError(
            code, "basis.constraint_field.loss_of_control_levels must be a list"
        )
    found = []
    for i, row in enumerate(levels):
        what = "basis.constraint_field.loss_of_control_levels[%s]" % i
        require_object(row, what, code="invalid_constraint_field")
        require_keys(row, _LOSS_LEVEL_FIELDS, what, code="invalid_constraint_field")
        level = row["level"]
        if level not in LOSS_OF_CONTROL_LEVELS:
            raise EngineError(
                "invalid_constraint_field",
                "%s.level must be one of %s" % (what, ", ".join(LOSS_OF_CONTROL_LEVELS)),
            )
        _require_nonempty_str(
            row["price"], "%s.price" % what, "invalid_constraint_field"
        )
        found.append(level)
    missing = [level for level in LOSS_OF_CONTROL_LEVELS if level not in found]
    dupes = [level for level in LOSS_OF_CONTROL_LEVELS if found.count(level) > 1]
    if missing or dupes or len(found) != len(LOSS_OF_CONTROL_LEVELS):
        detail = "loss_of_control_levels must contain each of %s exactly once" % (
            ", ".join(LOSS_OF_CONTROL_LEVELS),
        )
        if missing:
            detail += "; missing %s" % ", ".join(missing)
        if dupes:
            detail += "; duplicate %s" % ", ".join(dupes)
        raise EngineError(code, detail)
    return True


def carryover_ref_resolves(ref, steps_by_segment, characters):
    """True when `ref` names a segment step or a character-file entry.

    Step refs use the Addendum 4 `evidence_ref` form and are tried first.
    A string that matches that form and does not name a step does not fall
    through to a character entry.
    """
    if resolve_evidence_step(ref, steps_by_segment) is not None:
        return True
    if not isinstance(ref, str) or _EVIDENCE_REF.match(ref):
        return False
    return _character_archive_ref_resolves(ref, characters)


def _character_archive_ref_resolves(ref, characters):
    if not isinstance(characters, dict):
        return False
    match = _CHARACTER_ARCHIVE_REF.match(ref)
    if not match:
        return False
    character = characters.get(match.group(1))
    if not isinstance(character, dict):
        return False
    kind = match.group(2)
    rest = match.group(3)
    if kind == "psych_state" and rest is None:
        value = character.get("psych_state")
        return isinstance(value, str) and bool(value.strip())
    if kind == "profile" and isinstance(rest, str) and rest != "":
        profile = character.get("profile")
        return isinstance(profile, dict) and rest in profile
    if kind == "relations" and isinstance(rest, str) and rest != "":
        relations = character.get("relations")
        return isinstance(relations, dict) and rest in relations
    if kind == "memory" and isinstance(rest, str) and rest != "":
        memory = character.get("memory")
        if not isinstance(memory, list):
            return False
        return _memory_ref_resolves(rest, memory)
    return False


def validate_constraint_outcome(outcome, steps_by_segment, characters):
    """Close check for `closing.constraint_outcome`.

    `None` is `constraint_outcome_missing`. A present object with a bad
    shape, an empty `carryover_refs` when `landed_level` is not
    `deniable`, or an unresolvable ref is `invalid_constraint_outcome`.
    `deniable` may omit `carryover_refs` or set it to null or `[]`.
    Refs that are present are resolved for every level, including
    `deniable`.
    """
    if outcome is None:
        raise EngineError(
            "constraint_outcome_missing",
            "closing.constraint_outcome is required",
        )
    code = "invalid_constraint_outcome"
    require_object(outcome, "closing.constraint_outcome", code=code)
    for key in ("landed_level", "landing_ref"):
        if key not in outcome:
            raise EngineError(
                code, "closing.constraint_outcome missing %s" % key
            )
    level = outcome["landed_level"]
    if level not in LOSS_OF_CONTROL_LEVELS:
        raise EngineError(
            code,
            "closing.constraint_outcome.landed_level must be one of %s"
            % ", ".join(LOSS_OF_CONTROL_LEVELS),
        )
    _require_nonempty_str(
        outcome["landing_ref"], "closing.constraint_outcome.landing_ref", code
    )
    if "carryover_refs" not in outcome or outcome["carryover_refs"] is None:
        refs = []
    else:
        refs = require_list(
            outcome["carryover_refs"],
            "closing.constraint_outcome.carryover_refs",
            code=code,
        )
    if level != "deniable" and len(refs) == 0:
        raise EngineError(
            code,
            "carryover_refs must be non-empty when landed_level is %s" % level,
        )
    for i, ref in enumerate(refs):
        _require_nonempty_str(ref, "carryover_refs[%s]" % i, code)
        if not carryover_ref_resolves(ref, steps_by_segment, characters):
            raise EngineError(code, "carryover_ref %s does not resolve" % ref)
    return True


# C12B state-factor vocabulary. The factor string is the enum value.
# Polarity is fixed here. The analysis layer records factors; it does
# not apply sleep discounts or any other force-scale transform.
STATE_FACTORS_LOWER = (
    "deep_sleep",
    "ordinary_sleep",
    "drowsy",
    "body_awareness_high",
    "shame_threshold_lowered",
    "attention_occupied",
    "endurance_precedent",
    "after_drinking",
    "weak_unwell",
    "trusts_actor",
)
STATE_FACTORS_RAISE = (
    "awake_alert",
    "startled_alert",
    "guarded_or_angry",
    "home_ground_control",
    "ally_present",
    "fresh_resolve",
)
STATE_FACTOR_POLARITY = {}
for _factor in STATE_FACTORS_LOWER:
    STATE_FACTOR_POLARITY[_factor] = "lower"
for _factor in STATE_FACTORS_RAISE:
    STATE_FACTOR_POLARITY[_factor] = "raise"
_POLARITY_TOKENS = {
    "lower": frozenset(("lower", "lower")),
    "raise": frozenset(("raise", "raise")),
}
_ADVERSARIAL_VERDICTS = ("adversary_wins", "adversary_loses")
_STATE_ANALYSIS_FIELDS = ("person_id", "factor", "scope", "evidence_ref")
_GRADE_RATIONALE_FIELDS = ("grade", "passed", "rationale")
_ADVERSARIAL_REVIEW_FIELDS = (
    "target_grade",
    "attacked_rationale",
    "argument",
    "verdict",
    "final_ceiling",
)


def direction_has_c12b_fields(direction):
    """True when a direction object opted into the C12B record.

    Any one of the five keys is the mark. A direction with none of them
    is a pre-C12B record and is exempt from verify and from close.
    """
    return isinstance(direction, dict) and any(
        key in direction for key in C12B_DIRECTION_FIELDS
    )


def c12b_finding_kind(code, segment_id):
    """Gate code with the segment id deep_landed after the code base.

    `state_factor_unknown:<factor>` becomes
    `state_factor_unknown:<segment_id>:<factor>`. A code with no
    parameter becomes `<code>:<segment_id>`.
    """
    text = str(code)
    if ":" in text:
        base, rest = text.split(":", 1)
        return "%s:%s:%s" % (base, segment_id, rest)
    return "%s:%s" % (text, segment_id)


def validate_c12b_direction(direction, participants, steps_by_segment, characters):
    """Set-direction gate for state analysis, grade rationales, and one review.

    `participants` is the segment roster. `steps_by_segment` and
    `characters` are the Addendum 7 resolvers (`carryover_ref_resolves`).
    The adopted grade is the single `passed: true` row in
    `grade_rationales`. This function does not read `ceiling_level` and
    does not change a combination level.
    """
    require_object(direction, "direction", code="invalid_direction")
    _validate_state_analysis(direction, participants, steps_by_segment, characters)
    adopted, by_grade = _validate_grade_rationales(direction.get("grade_rationales"))
    g0 = _require_forward_selection(direction)
    review = _unwrap_adversarial_review(direction)
    _validate_adversarial_review(review, g0, adopted, by_grade)
    return True


def _participant_ids(participants):
    found = []
    if not isinstance(participants, list):
        return found
    for pid in participants:
        if isinstance(pid, str) and pid.strip() and pid.strip() not in found:
            found.append(pid.strip())
    return found


def _validate_state_analysis(direction, participants, steps_by_segment, characters):
    if "state_analysis" not in direction or direction.get("state_analysis") is None:
        raise EngineError(
            "state_analysis_missing",
            "direction.state_analysis is required",
        )
    rows = direction.get("state_analysis")
    if not isinstance(rows, list):
        raise EngineError("invalid_direction", "state_analysis must be a list")
    present = _participant_ids(participants)
    for i, row in enumerate(rows):
        what = "state_analysis[%s]" % i
        require_object(row, what, code="invalid_direction")
        require_keys(row, _STATE_ANALYSIS_FIELDS, what, code="invalid_direction")
        person = row.get("person_id")
        if not isinstance(person, str) or not person.strip():
            raise EngineError(
                "invalid_direction",
                "%s.person_id must be a non-empty string" % what,
            )
        person = person.strip()
        if person not in present:
            raise EngineError(
                "invalid_direction",
                "%s.person_id %s is not a participant" % (what, person),
            )
        factor = row.get("factor")
        if not isinstance(factor, str) or factor not in STATE_FACTOR_POLARITY:
            shown = factor if isinstance(factor, str) else ""
            raise EngineError(
                "state_factor_unknown:%s" % shown,
                "state factor %r is not in the vocabulary" % factor,
            )
        if "polarity" in row:
            canonical = STATE_FACTOR_POLARITY[factor]
            if row.get("polarity") not in _POLARITY_TOKENS[canonical]:
                raise EngineError(
                    "state_factor_polarity:%s" % factor,
                    "polarity of %s does not match the vocabulary (%s)"
                    % (factor, canonical),
                )
        _require_nonempty_str(row.get("scope"), "%s.scope" % what, "invalid_direction")
        ref = row.get("evidence_ref")
        if not isinstance(ref, str) or not ref.strip():
            shown = ref if isinstance(ref, str) else ""
            raise EngineError(
                "state_evidence_unresolvable:%s" % shown,
                "%s.evidence_ref does not resolve" % what,
            )
        if not carryover_ref_resolves(ref, steps_by_segment, characters):
            raise EngineError(
                "state_evidence_unresolvable:%s" % ref,
                "evidence_ref %s does not resolve" % ref,
            )
    if len(rows) == 0:
        if "state_analysis_note" not in direction or direction.get("state_analysis_note") is None:
            raise EngineError(
                "invalid_direction",
                "state_analysis_note is required when state_analysis is empty",
            )
        _require_nonempty_str(
            direction.get("state_analysis_note"),
            "state_analysis_note",
            "invalid_direction",
        )
    elif (
        "state_analysis_note" in direction
        and direction.get("state_analysis_note") is not None
    ):
        _require_nonempty_str(
            direction.get("state_analysis_note"),
            "state_analysis_note",
            "invalid_direction",
        )
    return True


def _validate_grade_rationales(rows):
    """Return (adopted_grade, by_grade).

    Coverage is every integer from 10 down to the single passed grade.
    The first missing grade, scanning from 10, is `grade_rationale_missing`.
    """
    if rows is None:
        raise EngineError("invalid_direction", "missing grade_rationales")
    items = require_list(rows, "grade_rationales", code="invalid_direction")
    by_grade = {}
    passed_grade = None
    for i, row in enumerate(items):
        what = "grade_rationales[%s]" % i
        require_object(row, what, code="invalid_direction")
        require_keys(row, _GRADE_RATIONALE_FIELDS, what, code="invalid_direction")
        grade = row.get("grade")
        if type(grade) is not int or grade < 0 or grade > 10:
            raise EngineError(
                "invalid_direction",
                "%s.grade must be an integer 0..10" % what,
            )
        if grade in by_grade:
            raise EngineError(
                "invalid_direction",
                "duplicate grade_rationales grade %s" % grade,
            )
        passed = row.get("passed")
        if type(passed) is not bool:
            raise EngineError(
                "invalid_direction",
                "%s.passed must be a boolean" % what,
            )
        rationale = _require_nonempty_str(
            row.get("rationale"), "%s.rationale" % what, "invalid_direction"
        )
        by_grade[grade] = {"grade": grade, "passed": passed, "rationale": rationale}
        if passed:
            if passed_grade is not None:
                raise EngineError(
                    "invalid_direction",
                    "grade_rationales has more than one passed grade",
                )
            passed_grade = grade
    if passed_grade is None:
        raise EngineError("invalid_direction", "grade_rationales has no passed grade")
    for grade in range(10, passed_grade - 1, -1):
        if grade not in by_grade:
            raise EngineError(
                "grade_rationale_missing:%s" % grade,
                "grade_rationales missing grade %s" % grade,
            )
    extras = [grade for grade in by_grade if grade < passed_grade]
    if extras:
        raise EngineError(
            "invalid_direction",
            "grade_rationales grade %s is below the adopted grade %s"
            % (min(extras), passed_grade),
        )
    return passed_grade, by_grade


def _require_forward_selection(direction):
    if "forward_selection" not in direction or direction.get("forward_selection") is None:
        raise EngineError("invalid_direction", "missing forward_selection")
    g0 = direction.get("forward_selection")
    if type(g0) is not int or g0 < 0 or g0 > 10:
        raise EngineError(
            "invalid_direction",
            "forward_selection must be an integer 0..10",
        )
    return g0


def _unwrap_adversarial_review(direction):
    """One review object. A list is a round list; more than one round errors."""
    if "adversarial_review" not in direction or direction.get("adversarial_review") is None:
        raise EngineError(
            "adversarial_review_missing",
            "adversarial_review is required",
        )
    review = direction.get("adversarial_review")
    if isinstance(review, list):
        if len(review) == 0:
            raise EngineError(
                "adversarial_review_missing",
                "adversarial_review is empty",
            )
        if len(review) > 1:
            raise EngineError(
                "adversarial_rounds_multiple",
                "adversarial_review has %s rounds" % len(review),
            )
        review = review[0]
    if not isinstance(review, dict):
        raise EngineError("invalid_direction", "adversarial_review must be an object")
    return review


def _required_target_grade(g0):
    """Target grade for a non-exempt forward selection, or None when exempt."""
    if g0 >= 6:
        return None
    if g0 >= 3:
        return g0 + 1
    return 3


def _attacked_rationale_points(attacked, entry):
    """True when `attacked` names the target grade's rationale row."""
    if isinstance(attacked, str):
        return attacked == entry["rationale"]
    if isinstance(attacked, dict):
        if "grade" in attacked and attacked.get("grade") != entry["grade"]:
            return False
        if "rationale" in attacked and attacked.get("rationale") != entry["rationale"]:
            return False
        return "grade" in attacked or "rationale" in attacked
    return False


def _validate_adversarial_review(review, g0, adopted, by_grade):
    if g0 >= 6:
        if review.get("exempt") is not True:
            raise EngineError(
                "invalid_direction",
                "forward_selection %s requires adversarial_review.exempt true" % g0,
            )
        if review.get("forward_selection") != g0:
            raise EngineError(
                "invalid_direction",
                "adversarial_review.forward_selection must equal forward_selection",
            )
        if adopted != g0:
            raise EngineError(
                "adversarial_ceiling_mismatch",
                "exempt review requires adopted grade %s == forward_selection %s"
                % (adopted, g0),
            )
        return True
    if review.get("exempt") is True:
        raise EngineError(
            "adversarial_review_missing",
            "forward_selection %s requires a review" % g0,
        )
    require_keys(
        review,
        _ADVERSARIAL_REVIEW_FIELDS,
        "adversarial_review",
        code="invalid_direction",
    )
    required = _required_target_grade(g0)
    target = review.get("target_grade")
    if type(target) is not int or target != required:
        raise EngineError(
            "adversarial_target_wrong",
            "target_grade must be %s for forward_selection %s" % (required, g0),
        )
    verdict = review.get("verdict")
    if verdict not in _ADVERSARIAL_VERDICTS:
        raise EngineError(
            "invalid_direction",
            "adversarial_review.verdict must be adversary_wins or adversary_loses",
        )
    final_ceiling = review.get("final_ceiling")
    if type(final_ceiling) is not int or final_ceiling < 0 or final_ceiling > 10:
        raise EngineError(
            "invalid_direction",
            "adversarial_review.final_ceiling must be an integer 0..10",
        )
    _require_nonempty_str(
        review.get("argument"),
        "adversarial_review.argument",
        "invalid_direction",
    )
    if verdict == "adversary_wins":
        if final_ceiling != target or adopted != final_ceiling:
            raise EngineError(
                "adversarial_ceiling_mismatch",
                "adversary_wins requires final_ceiling == target_grade == adopted grade",
            )
    elif adopted != g0:
        raise EngineError(
            "adversarial_ceiling_mismatch",
            "adversary_loses requires adopted grade == forward_selection",
        )
    entry = by_grade.get(target)
    if entry is None:
        raise EngineError(
            "grade_rationale_missing:%s" % target,
            "grade_rationales missing grade %s" % target,
        )
    if not _attacked_rationale_points(review.get("attacked_rationale"), entry):
        raise EngineError(
            "invalid_direction",
            "attacked_rationale does not point at grade %s" % target,
        )
    return True
