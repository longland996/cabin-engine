"""Pre-flight checks: the submission validators, run without writing.

`check <kind>` runs the same validators the real command will run,
collects every error it can reach in one pass, and writes nothing.
The point is that a malformed input is fully diagnosed before
submission instead of being learned one rejection at a time.

Kinds that validate against an open segment take
`check <kind> <datadir> <file>` (same argument order as the real
commands). Standalone kinds take `check <kind> <file>`.
"""

from __future__ import annotations

import copy

from engine.cockpit import apply_touch
from engine.dayrefresh import validate_day_refresh
from engine.commands import (
    _abc_ctx,
    _seed_contest_state,
    _all_characters,
    _axes_ctx,
    _beat_validation_currents,
    _enforce_c12b_gate,
    _enforce_constraint_field_gate,
    _enforce_constraint_outcome,
    _enforce_derivation_writeback,
    _enforce_direction_inputs_gate,
    _find_day_segment,
    _load_current,
    _load_perturbations,
    _load_threats,
    _normalize_next_step_targets,
    _package_count,
    _pair_constant_keys,
    _registration_context,
    _require_datadir,
    _validate_segment_class_declaration,
    _validate_tendency_options,
    plan_close_writeback,
    _clothing_armed_start,
    _reconcile_clothing_close,
)
from engine.pipeline import load_record
from engine import presence as presence_mod
from engine import skeleton as skeleton_mod
from engine.compute import validate_claims
from engine import config as config_mod
from engine.errors import EngineError
from engine.replan import REPLAN_RECORD_KEYS, plan_replan
from engine.schema import (
    DAY_STATUSES,
    NODE_CLASSES,
    STATE_PARTS,
    validate_beat_records,
    finalize_beat_records,
    validate_closing_time_budget,
    validate_direction,
    validate_direction_proof,
    validate_grains,
    validate_rescript_boundary,
    validate_steps_complete,
)
from engine.settle import (
    ANOMALY_CLASSES,
    ANOMALY_TAGS,
    CARE_AUTHENTICITY_VALUES,
    exposure_sites,
    FACT_TYPES,
    INTIMACY_FACT_TYPES,
    SEVERITY_BASE,
    STANCE_VALUES,
    SUBMISSION_CLAUSES,
    normalize_activity_kind,
    validate_facts_document,
)
from engine.store import Paths, read_json

STANDALONE_KINDS = ("day-segment", "day", "intent")
DATA_KINDS = (
    "segment",
    "direction",
    "beats",
    "stimulus",
    "facts",
    "closing",
    "compartment-touch",
    "replan",
    "rescript",
    "day_refresh",
)
KINDS = STANDALONE_KINDS + DATA_KINDS


def _collect(errors, fn):
    """Run one validator; append its EngineError instead of raising."""
    try:
        return fn()
    except EngineError as exc:
        errors.append({"code": exc.code, "detail": exc.detail})
        return None


def _text(value):
    return isinstance(value, str) and bool(value.strip())


# ---------------------------------------------------------------- day axis

def _check_day_segment(doc, errors, label):
    if not isinstance(doc, dict):
        errors.append({"code": "invalid_day_segment", "detail": "%s is not an object" % label})
        return
    for key in ("id", "start", "end", "participants", "status"):
        if key not in doc:
            errors.append(
                {"code": "invalid_day_segment", "detail": "%s missing %s" % (label, key)}
            )
    if "id" in doc and not _text(doc.get("id")):
        errors.append({"code": "invalid_day_segment", "detail": "%s.id is empty" % label})
    if "status" in doc and doc.get("status") not in DAY_STATUSES:
        errors.append(
            {
                "code": "invalid_day_segment",
                "detail": "%s.status must be one of: %s"
                % (label, ", ".join(DAY_STATUSES)),
            }
        )
    if "node_class" in doc and doc.get("node_class") not in NODE_CLASSES:
        errors.append(
            {
                "code": "invalid_day_segment",
                "detail": "%s.node_class must be one of: %s"
                % (label, ", ".join(NODE_CLASSES)),
            }
        )
    participants = doc.get("participants")
    if "participants" in doc:
        if not isinstance(participants, list) or not participants:
            errors.append(
                {"code": "invalid_day_segment", "detail": "%s.participants is empty" % label}
            )
        elif any(not _text(pid) for pid in participants):
            errors.append(
                {
                    "code": "invalid_day_segment",
                    "detail": "%s.participants holds an empty id" % label,
                }
            )
    if "activity_kind" in doc:
        _collect(errors, lambda: normalize_activity_kind(doc.get("activity_kind")))


def _check_day(doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_day", "detail": "day is not an object"}]
    segments = doc.get("segments")
    if not isinstance(segments, list) or not segments:
        return [{"code": "invalid_day", "detail": "day.segments is missing or empty"}]
    seen = set()
    for i, entry in enumerate(segments):
        _check_day_segment(entry, errors, "segments[%s]" % i)
        if isinstance(entry, dict):
            seg_id = entry.get("id")
            if seg_id in seen:
                errors.append(
                    {"code": "invalid_day", "detail": "duplicate segment id %s" % seg_id}
                )
            seen.add(seg_id)
            if i and isinstance(segments[i - 1], dict):
                prev_end = segments[i - 1].get("end")
                if prev_end is not None and entry.get("start") != prev_end:
                    errors.append(
                        {
                            "code": "axis_gap",
                            "detail": "segments[%s].start %s != segments[%s].end %s"
                            % (i, entry.get("start"), i - 1, prev_end),
                        }
                    )
    return errors


# ---------------------------------------------------------------- facts

_PAIR_TYPES = (
    "submission",
    "resistance_success",
    "sanction_reward",
    "sanction_punishment",
    "daily_negative",
    "coerced_touch",
    "coerced_deep",
    "coerced_complete",
    "stance",
    "shared_positive",
    "physical_intimacy",
    "care_or_confide",
    "betrayal_or_conflict",
    "indirect_clue",
    "direct_witness",
    "credible_explanation",
)


def _prescan_fact(fact, errors, label):
    """Per-fact shape scan: type and vocabulary errors, itemised."""
    if not isinstance(fact, dict):
        errors.append({"code": "invalid_fact", "detail": "%s is not an object" % label})
        return
    ftype = fact.get("type")
    if ftype not in FACT_TYPES:
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.type %r is not a fact type" % (label, ftype),
            }
        )
        return
    for key in ("delta", "value", "amount"):
        if key in fact:
            errors.append(
                {
                    "code": "invalid_fact",
                    "detail": "%s carries %s; executors file variables, never numbers"
                    % (label, key),
                }
            )
    if ftype in _PAIR_TYPES:
        for key in ("from", "to"):
            if not _text(fact.get(key)):
                errors.append(
                    {"code": "invalid_fact", "detail": "%s.%s is missing" % (label, key)}
                )
    if ftype == "submission" and fact.get("grade") not in SUBMISSION_CLAUSES:
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.grade must be one of: %s"
                % (label, ", ".join(SUBMISSION_CLAUSES)),
            }
        )
    if ftype == "stance" and fact.get("stance") not in STANCE_VALUES:
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.stance must be one of: %s"
                % (label, ", ".join(STANCE_VALUES)),
            }
        )
    if ftype == "care_or_confide" and fact.get("authenticity") not in CARE_AUTHENTICITY_VALUES:
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.authenticity must be one of: %s"
                % (label, ", ".join(CARE_AUTHENTICITY_VALUES)),
            }
        )
    if ftype == "exposure" and fact.get("site") not in exposure_sites():
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.site must be one of: %s"
                % (label, ", ".join(sorted(exposure_sites()))),
            }
        )
    if ftype == "threat" and fact.get("severity") not in SEVERITY_BASE:
        errors.append(
            {
                "code": "invalid_fact",
                "detail": "%s.severity must be one of: %s"
                % (label, ", ".join(SEVERITY_BASE)),
            }
        )
    if ftype == "anomaly_registration":
        if fact.get("tag") not in ANOMALY_TAGS:
            errors.append(
                {
                    "code": "invalid_fact",
                    "detail": "%s.tag must be one of: %s"
                    % (label, ", ".join(ANOMALY_TAGS)),
                }
            )
        if fact.get("classification") not in ANOMALY_CLASSES:
            errors.append(
                {
                    "code": "invalid_fact",
                    "detail": "%s.classification must be one of: %s"
                    % (label, ", ".join(ANOMALY_CLASSES)),
                }
            )


def _facts_context(paths, current):
    seg_id = str(current["segment_id"])
    known = set(_all_characters(paths))
    threats = _load_threats(paths)
    threat_ids = [str(item.get("threat_id")) for item in threats if item.get("threat_id")]
    return seg_id, known, threat_ids


def _check_facts_doc(paths, current, doc, errors, stimulus_only=False):
    if not isinstance(doc, dict):
        errors.append({"code": "invalid_fact", "detail": "document is not an object"})
        return
    seg_id, known, threat_ids = _facts_context(paths, current)
    facts = doc.get("facts")
    if not isinstance(facts, list):
        errors.append({"code": "invalid_fact", "detail": "facts is not a list"})
        return
    for i, fact in enumerate(facts):
        _prescan_fact(fact, errors, "facts[%s]" % i)
        if stimulus_only and isinstance(fact, dict):
            if fact.get("type") != "stimulus":
                errors.append(
                    {
                        "code": "invalid_fact",
                        "detail": "facts[%s] is %s; stimulus filing accepts stimulus only"
                        % (i, fact.get("type")),
                    }
                )
            duration = fact.get("duration_min")
            if not isinstance(duration, (int, float)) or duration <= 0:
                errors.append(
                    {
                        "code": "invalid_fact",
                        "detail": "facts[%s].duration_min must be positive" % i,
                    }
                )
    stance_pairs = {
        (fact.get("from"), fact.get("to"))
        for fact in facts
        if isinstance(fact, dict) and fact.get("type") == "stance"
    }
    for i, fact in enumerate(facts):
        if (
            isinstance(fact, dict)
            and fact.get("type") in INTIMACY_FACT_TYPES
            and (fact.get("from"), fact.get("to")) not in stance_pairs
        ):
            errors.append(
                {
                    "code": "stance_missing",
                    "detail": "facts[%s] %s %s->%s has no same-direction stance fact"
                    % (i, fact.get("type"), fact.get("from"), fact.get("to")),
                }
            )
    _collect(
        errors,
        lambda: validate_facts_document(
            {"segment_id": seg_id, "facts": facts} if stimulus_only else doc,
            seg_id,
            known,
            threat_ids,
            _registration_context(paths, current),
            pair_constants=_pair_constant_keys(paths),
            participants=current.get("participants"),
        ),
    )
    _collect(errors, lambda: validate_claims(doc.get("claims"), known))


# ---------------------------------------------------------------- kinds

def _check_segment(paths, doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_segment", "detail": "segment is not an object"}]
    for key in ("segment_id", "participants"):
        if key not in doc:
            errors.append({"code": "invalid_segment", "detail": "segment missing %s" % key})
    for field in ("steps", "direction", "grains"):
        if doc.get(field):
            errors.append(
                {
                    "code": "pipeline_bypass",
                    "detail": "segment file carries %s; it is produced by the pipeline" % field,
                }
            )
    participants = doc.get("participants")
    if isinstance(participants, list) and participants:
        for pid in participants:
            if not paths.character(str(pid)).is_file():
                errors.append(
                    {"code": "missing_character_file", "detail": "no character file for %s" % pid}
                )
    elif "participants" in doc:
        errors.append({"code": "invalid_segment", "detail": "participants is empty"})
    if "activity_kind" in doc:
        _collect(errors, lambda: normalize_activity_kind(doc.get("activity_kind")))
    candidate = copy.deepcopy(doc)
    if not isinstance(candidate.get("basis"), dict):
        candidate["basis"] = {}
    _collect(
        errors,
        lambda: _enforce_constraint_field_gate(candidate, paths, "check"),
    )
    seg_id = doc.get("segment_id")
    if _text(seg_id):
        day = read_json(paths.day)
        day_seg = _find_day_segment(day, seg_id)
        if day_seg is None:
            errors.append(
                {"code": "segment_not_pending", "detail": "no day.json segment with id %s" % seg_id}
            )
        elif day_seg.get("status") not in ("pending", "current"):
            errors.append(
                {"code": "segment_not_pending", "detail": "segment %s is not pending" % seg_id}
            )
    return errors


def _check_direction(paths, current, doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_segment", "detail": "direction file is not an object"}]
    for key in ("direction", "grains"):
        if key not in doc:
            errors.append(
                {"code": "invalid_segment", "detail": "direction file missing %s" % key}
            )
    # Mirror set-direction's placement normalization on a copy so a
    # top-level/direction next_step_targets conflict surfaces at
    # check time; the canonical home is direction.next_step_targets.
    _collect(errors, lambda: _normalize_next_step_targets(copy.deepcopy(doc)))
    direction = doc.get("direction")
    if isinstance(direction, dict):
        _collect(errors, lambda: validate_direction(direction))
        # Existence-proof mirror without the requirement: a submitted
        # direction carrying proof keys is checked in full here; one
        # without them is refused by set-direction itself.
        _collect(
            errors,
            lambda: validate_direction_proof(direction, required=False),
        )
    if "grains" in doc:
        _collect(
            errors,
            lambda: validate_grains(doc["grains"], current.get("start"), current.get("end")),
        )
    _collect(
        errors,
        lambda: _enforce_direction_inputs_gate(
            current, paths, based_on_inputs=doc.get("based_on_inputs")
        ),
    )
    if isinstance(direction, dict):
        _collect(errors, lambda: _enforce_c12b_gate(current, paths, direction))
    def _class_and_tendency():
        seg_class, _driver = _validate_segment_class_declaration(
            current, paths, doc
        )
        _validate_tendency_options(current, paths, doc, seg_class)

    _collect(errors, _class_and_tendency)
    return errors


def _check_beats(paths, current, doc):
    errors = []
    direction = current.get("direction") or {}
    tier = direction.get("adopted")
    if not tier:
        return [
            {"code": "direction_not_set", "detail": "beats need the segment direction first"}
        ]
    if not isinstance(doc, list) or not doc:
        return [{"code": "invalid_beats", "detail": "beats file is not a non-empty list"}]
    participants = [str(p) for p in current.get("participants") or []]
    if len(participants) < 2:
        return [
            {
                "code": "invalid_beats",
                "detail": "beat records apply only to multi-participant segments",
            }
        ]
    record_doc_pre = load_record(paths, str(current["segment_id"]))
    if (record_doc_pre or {}).get("segment_class") == "multi_daily":
        return [
            {
                "code": "invalid_beats",
                "detail": "beat records apply only to multi-escalated segments; "
                "this segment is multi_daily (certify with segment beats, no file)",
            }
        ]
    currents = _beat_validation_currents(paths, str(current["segment_id"]), participants)
    covered = set()
    for i, record in enumerate(doc):
        if not isinstance(record, dict) or not isinstance(record.get("grain"), int):
            errors.append(
                {"code": "beat_record_invalid", "detail": "beats[%s] has no grain index" % i}
            )
            continue
        covered.add(record["grain"])
        _collect(
            errors,
            lambda record=record: validate_beat_records(
                # Mirror segment beats certification: the filed record
                # carries no rolls under the program-drawn PK contract,
                # so finalize (draw + adjudicate) before validating.
                finalize_beat_records(
                    [record], participants, tier, currents=currents,
                    tendency_options=current.get("tendency_options"),
                    segment_id=str(current["segment_id"]),
                    abc_ctx=_seed_contest_state(
                        paths, str(current["segment_id"]),
                        _abc_ctx(paths, current), record["grain"]),
                    axes_ctx=_axes_ctx(paths, current),
                    absent=presence_mod.absent_candidates(current) or [],
                ),
                participants, tier, [record["grain"]], currents=currents,
                tendency_options=current.get("tendency_options"),
                # Mirror segment beats: multi_daily was refused above, so
                # this segment is on the multi_escalated regime; the Q30(10)
                # initiative gate arms when a bystander exists to screen.
                require_initiative=(
                    len(participants)
                    - len(presence_mod.absent_candidates(current) or [])
                    >= 3
                ),
                # Mirror segment beats: the mechanism-competition gate
                # (2026-12-10) arms for every multi_escalated certification.
                require_mechanism_diversity=True,
                require_premise_clean=True,
                segment_id=str(current["segment_id"]),
                abc_ctx=_seed_contest_state(
                    paths, str(current["segment_id"]),
                    _abc_ctx(paths, current), record["grain"]),
                axes_ctx=_axes_ctx(paths, current),
                absent=presence_mod.absent_candidates(current) or [],
            ),
        )
    # Mirror segment beats: one call certifies exactly the next
    # uncertified grain — a whole-segment file is not submittable.
    record_doc = load_record(paths, str(current["segment_id"]))
    certified = list((record_doc or {}).get("beats_certified") or [])
    expected = [
        g.get("index") for g in current.get("grains") or [] if isinstance(g, dict)
    ]
    remaining = [g for g in expected if g not in certified]
    if not remaining:
        errors.append(
            {
                "code": "beat_not_sequential",
                "detail": "every grain is already certified",
            }
        )
    elif covered != {remaining[0]}:
        errors.append(
            {
                "code": "beat_not_sequential",
                "detail": "beats cover grains %s; this call must certify grain %s only"
                % (sorted(covered), remaining[0]),
            }
        )
    return errors


def _check_closing(paths, current, doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_closing", "detail": "closing is not an object"}]
    for key in ("participants", "segment_end_sync", "verification"):
        if key not in doc:
            errors.append({"code": "invalid_closing", "detail": "closing missing %s" % key})
    absent = set(presence_mod.absent_candidates(current) or [])
    participants = [
        str(p) for p in current.get("participants") or [] if str(p) not in absent
    ]
    parts = doc.get("participants")
    if isinstance(parts, dict):
        for pid in participants:
            entry = parts.get(pid)
            if not isinstance(entry, dict):
                errors.append(
                    {"code": "invalid_closing", "detail": "missing participant %s" % pid}
                )
                continue
            for part in STATE_PARTS:
                if not _text(entry.get(part)):
                    if part == "clothing" and _clothing_armed_start(paths, current, pid):
                        continue
                    errors.append(
                        {
                            "code": "invalid_closing",
                            "detail": "missing %s for %s" % (part, pid),
                        }
                    )
            memory = entry.get("memory")
            if not isinstance(memory, list):
                errors.append(
                    {"code": "invalid_closing", "detail": "missing memory for %s" % pid}
                )
            else:
                for i, row in enumerate(memory):
                    if not isinstance(row, dict) or not _text(row.get("time")) or not _text(row.get("text")):
                        errors.append(
                            {
                                "code": "invalid_closing",
                                "detail": "memory[%s] for %s needs time and text" % (i, pid),
                            }
                        )
        extra = [k for k in parts if k not in participants]
        if extra:
            errors.append(
                {"code": "invalid_closing", "detail": "unknown participants: %s" % ", ".join(extra)}
            )
        _collect(errors, lambda: _enforce_derivation_writeback(paths, current, parts))
        _collect(
            errors,
            lambda: _reconcile_clothing_close(paths, current, copy.deepcopy(parts)),
        )
    def _skeleton_check():
        beats = None
        beats_path = paths.beats(str(current["segment_id"]))
        if beats_path.is_file():
            beats = read_json(beats_path)
            if isinstance(beats, dict):
                beats = beats.get("beats")
        required = (
            current.get("segment_class") == "multi_escalated"
            or any(
                isinstance(b, dict) and b.get("landed")
                for b in (beats or [])
            )
        )
        skeleton_mod.validate_skeleton(
            doc.get("perceived_skeleton"), current, beats,
            skeleton_mod.character_names(paths.root), required=required,
        )
    _collect(errors, _skeleton_check)
    _collect(errors, lambda: validate_closing_time_budget(doc, current))
    _collect(errors, lambda: _enforce_constraint_outcome(paths, current, doc))
    verification = doc.get("verification")
    if isinstance(verification, dict):
        seg_id = str(current["segment_id"])
        grains = len(current.get("grains") or [])
        on_pipeline = load_record(paths, seg_id) is not None
        expected_grains = grains if on_pipeline else 5
        if verification.get("grains_executed") != expected_grains:
            errors.append(
                {
                    "code": "invalid_closing",
                    "detail": "verification.grains_executed must be %s (counted from the segment)"
                    % expected_grains,
                }
            )
        pkg_count = _package_count(paths, seg_id)
        if verification.get("packages_checked") != pkg_count:
            errors.append(
                {
                    "code": "invalid_closing",
                    "detail": "verification.packages_checked must be %s" % pkg_count,
                }
            )
    world = read_json(paths.world)
    _collect(
        errors,
        lambda: plan_close_writeback(paths, doc, world, str(current["segment_id"])),
    )
    return errors


def _check_rescript(paths, current, doc):
    errors = []
    seg_id = str(current.get("segment_id"))
    docset = _load_perturbations(paths)
    pending = [
        entry
        for entry in docset.get("queue") or []
        if entry.get("status") == "pending"
        and seg_id in (entry.get("affects_segments") or [])
    ]
    if not pending:
        return [
            {
                "code": "no_pending_perturbation",
                "detail": "no pending perturbation touches %s; a rescript cannot be applied" % seg_id,
            }
        ]
    if not isinstance(doc, dict):
        return [{"code": "invalid_rescript", "detail": "rescript is not an object"}]
    if doc.get("segment_id") != seg_id:
        errors.append(
            {"code": "invalid_rescript", "detail": "rescript segment_id must match %s" % seg_id}
        )
    steps = doc.get("steps")
    if not steps:
        errors.append({"code": "invalid_rescript", "detail": "rescript carries no steps"})
    else:
        _collect(errors, lambda: validate_steps_complete(steps))
        _collect(
            errors,
            lambda: validate_rescript_boundary(
                current.get("steps"), steps, pending[0]["boundary_time"]
            ),
        )
    return errors


def _check_replan(paths, doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_replan", "detail": "replan is not an object"}]
    required = set(REPLAN_RECORD_KEYS) - {"applied_digest"}
    allowed = required | {"axis_adoption"}
    for key in doc:
        if key not in allowed:
            errors.append(
                {"code": "invalid_replan", "detail": "replan carries unexpected key %s" % key}
            )
    for key in sorted(required):
        if key not in doc:
            errors.append({"code": "invalid_replan", "detail": "replan missing %s" % key})
    if not errors:
        _collect(errors, lambda: plan_replan(paths, doc))
    return errors


def _check_intent(doc):
    errors = []
    if not isinstance(doc, dict):
        return [{"code": "invalid_intent", "detail": "intent is not an object"}]
    if not _text(doc.get("action_segment")):
        errors.append({"code": "invalid_intent", "detail": "action_segment is empty"})
    perceivable = doc.get("perceivable")
    if not isinstance(perceivable, list):
        errors.append({"code": "invalid_intent", "detail": "perceivable is not a list"})
    else:
        for i, row in enumerate(perceivable):
            if not isinstance(row, dict) or not _text(row.get("text")):
                errors.append(
                    {"code": "invalid_intent", "detail": "perceivable[%s] needs text" % i}
                )
    if not isinstance(doc.get("citations"), list):
        errors.append({"code": "invalid_intent", "detail": "citations is not a list"})
    return errors


# ---------------------------------------------------------------- entry

def run_check(kind, datadir, file_path):
    """Validate one input file without writing anything.

    Returns {"ok", "kind", "errors": [{code, detail}]}; ok is False
    when any validator objected. The caller (cli.main) turns a False
    ok into exit code 1.
    """
    if kind not in KINDS:
        raise EngineError("usage", "check kind must be one of: %s" % ", ".join(KINDS))
    if datadir:
        config_mod.bind(datadir)
    try:
        doc = read_json(file_path)
    except EngineError as exc:
        return (
            {"ok": False, "kind": kind, "errors": [{"code": exc.code, "detail": exc.detail}]},
            None,
            None,
        )
    if kind == "day-segment":
        errors = []
        _check_day_segment(doc, errors, "day-segment")
    elif kind == "day":
        errors = _check_day(doc)
    elif kind == "intent":
        errors = _check_intent(doc)
    else:
        paths = Paths(datadir)
        try:
            _require_datadir(paths)
        except EngineError as exc:
            return (
                {"ok": False, "kind": kind, "errors": [{"code": exc.code, "detail": exc.detail}]},
                None,
                None,
            )
        if kind == "segment":
            errors = _check_segment(paths, doc)
        elif kind == "compartment-touch":
            world = read_json(paths.world)
            errors = []
            _collect(errors, lambda: apply_touch(paths, doc, world))
        elif kind == "replan":
            errors = _check_replan(paths, doc)
        elif kind == "day_refresh":
            errors = []
            _collect(errors, lambda: validate_day_refresh(paths, doc))
        else:
            try:
                current = _load_current(paths)
            except EngineError as exc:
                return (
                    {
                        "ok": False,
                        "kind": kind,
                        "errors": [{"code": exc.code, "detail": exc.detail}],
                    },
                    None,
                    None,
                )
            if kind == "direction":
                errors = _check_direction(paths, current, doc)
            elif kind == "beats":
                errors = _check_beats(paths, current, doc)
            elif kind == "stimulus":
                errors = []
                _check_facts_doc(paths, current, doc, errors, stimulus_only=True)
            elif kind == "facts":
                errors = []
                _check_facts_doc(paths, current, doc, errors)
            elif kind == "closing":
                errors = _check_closing(paths, current, doc)
            elif kind == "rescript":
                errors = _check_rescript(paths, current, doc)
            else:  # pragma: no cover - KINDS guard above
                errors = []
    seen = set()
    unique = []
    for entry in errors:
        key = (entry["code"], entry["detail"])
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    return {"ok": not unique, "kind": kind, "errors": unique}, None, None
