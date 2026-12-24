"""Implementations of every engine CLI command."""

from __future__ import annotations

import copy
import json
import random
from collections import Counter
from pathlib import Path

from engine import abc as abc_mod
from engine import config as config_mod
from engine import cabin as cabin_mod
from engine import clothing as clothing_mod
from engine import axes as ss_mod
from engine import skeleton as skeleton_mod
from engine import self_knowledge as self_knowledge_mod
from engine.errors import EngineError
from engine.pipeline import (
    advance as _pipeline_advance,
    certify_beat as _pipeline_certify_beat,
    freeze_coverage as _pipeline_freeze_coverage,
    load_record as _load_pipeline_record,
    new_record as _new_pipeline_record,
    regress_for_rewalk as _pipeline_regress_rewalk,
    require_stage as _pipeline_require,
    stamp_rescript as _pipeline_stamp_rescript,
)
from engine.compute import (
    check_phenomena_acks,
    check_shame_perception,
    compute_sequence,
    fact_grain_map,
    needs_compute,
    precheck_detail,
    shame_at_grain_map,
    validate_claims,
    validate_shame_events,
)
from engine.params import (
    apply_pair_record,
    apply_personal_record,
    character_rel_is_character_file,
    classify_params_record,
    initial_pairs_state,
    initial_personal_state,
    pair_constant_keys,
    validate_character_params,
    validate_pairs_document,
    validate_pairs_state,
    validate_personal_state,
)
from engine.progression import (
    apply_development,
    apply_segment as apply_progression_segment,
    classify_scene,
    load_store as load_progression_store,
    progression_section,
)
from engine.willingness import (
    command_delay,
    currents_from_states,
    effect_profile,
    ledger,
    pair_bands,
    pair_cell,
    parse_willingness_request,
    public_ledger,
)
from engine.settle import (
    ANOMALY_TAGS,
    COERCED_TIER_VALUES,
    anomaly_ref_resolves,
    body_seconds,
    fact_acting_ids,
    fact_ref_kind,
    fact_ref_resolves,
    normalize_activity_kind,
    present_roster,
    preview_clauses,
    settle_close,
    settle_open,
    settlement_instants,
    validate_facts_document,
)
from engine.cockpit import (
    apply_touch,
    cockpit_checksum,
    cockpit_findings,
    plan_close_writeback,
    read_cockpit,
)
from engine.replan import (
    adoption_record_rel,
    params_current_checksum,
    plan_replan,
    replan_findings,
    replan_log_entry,
    replan_record_rel,
    require_prior_replan,
)
from engine.records import (
    append_update_log,
    attach_memory_view,
    attach_memory_views,
    build_seats,
    get_record as record_get,
    latest_entry as record_latest_entry,
    mandatory_response_refs,
    seat_record_ids,
    stage_appends as stage_record_appends,
)
from engine.cast import cast_draw_findings_for_segment
from engine import ignition as ignition_mod
from engine import presence as presence_mod
from engine.passby import passby_findings_for_segment
from engine.behaviors import (
    assert_handover_clear,
    behavior_findings,
    constraint_checksum,
    constraint_rows,
    empty_document,
    list_payload,
    load_document,
    plan_add,
    plan_settle,
    prepare_clock,
    due_payload,
    visible_behaviors,
)
from engine.timeline import (
    default_state as default_timeline_state,
    load_state as load_timeline_state,
    plan_resume as plan_timeline_resume,
    plan_stop as plan_timeline_stop,
    require_advancing as require_timeline_advancing,
    validate_stop_payload as validate_timeline_stop_payload,
)
from engine.schema import (
    COMPARTMENT_KEYS,
    SEGMENT_FIELDS,
    STATE_PARTS,
    classify_drive,
    is_legacy_free_text_drive,
    nonempty_text,
    require_keys,
    require_list,
    require_object,
    adopted_tier_name,
    segment_grain_indexes,
    appointment_ref_key,
    entry_claims_fulfilled,
    validate_appointments,
    validate_basis_open_goals,
    validate_basis_constraint_field,
    validate_constraint_outcome,
    constraint_field_is_new_shape,
    validate_criterion,
    validate_beat_records,
    finalize_beat_records,
    shared_knowledge_pairs,
    tendency_entries,
    combination_state_set,
    validate_closing_time_budget,
    validate_direction,
    validate_c12b_direction,
    direction_has_c12b_fields,
    c12b_finding_kind,
    validate_direction_proof,
    direction_has_proof_fields,
    validate_drive_provenance,
    validate_excitement_satiety,
    validate_fulfilment_gate,
    _validate_one_review,
    validate_goal_attempts,
    validate_grains,
    validate_imported_json,
    validate_intent,
    validate_odds,
    validate_outlook_object,
    validate_perturbations_document,
    validate_perturbation_input,
    validate_rescript_appointments,
    validate_rescript_boundary,
    validate_rescript_day,
    validate_step_state_tags,
    validate_steps_complete,
    parse_iso8601,
    canonical_json,
)
from engine.store import (
    Paths,
    Transaction,
    encode_json,
    now_iso,
    read_json,
    read_json_optional,
    read_text,
    relpath,
    sha256_bytes,
    sha256_text,
)


WORLD_SKELETON = {
    "version": 0,
    "world_time": "",
    "last_settled_time": "",
    "current_segment_id": None,
    "characters": {},
    "unresolved": [],
}

DAY_SKELETON = {
    "date": "",
    "version": 0,
    "segments": [],
}

SEEDS_SKELETON = {
    "pools": [],
}


def run_init(datadir):
    root = Path(datadir)
    if root.exists():
        try:
            if any(root.iterdir()):
                raise EngineError("datadir_not_empty", str(root))
        except FileNotFoundError:
            pass
    root.mkdir(parents=True, exist_ok=True)
    tx = Transaction(root)
    tx.write_json("world.json", copy.deepcopy(WORLD_SKELETON))
    tx.write_json("day.json", copy.deepcopy(DAY_SKELETON))
    tx.write_json("seeds.json", copy.deepcopy(SEEDS_SKELETON))
    tx.write_text("rules/preamble.txt", "")
    tx.write_text("log/audit.jsonl", "")
    tx.mkdir("characters")
    tx.mkdir("archive")
    tx.mkdir("work")
    tx.mkdir("params")
    hashes = tx.commit()
    return {"datadir": str(root)}, hashes, None


def run_import(datadir, srcdir, mapping_path):
    paths = Paths(datadir)
    _require_datadir(paths)
    srcdir = Path(srcdir)
    mapping = read_json(mapping_path)
    require_object(mapping, "mapping", code="invalid_mapping")

    archive_files = []
    if paths.archive.is_dir():
        archive_files = [p for p in paths.archive.rglob("*") if p.is_file()]
    archive_nonempty = bool(archive_files)

    planned = []
    for src_rel, dest_rel in mapping.items():
        if not isinstance(src_rel, str) or not isinstance(dest_rel, str):
            raise EngineError("invalid_mapping", "mapping keys and values must be strings")
        dest_rel = relpath(dest_rel)
        _assert_inside(paths.root, dest_rel)
        if dest_rel == "params" or dest_rel.startswith("params/"):
            raise EngineError(
                "invalid_mapping",
                "params/ is engine-owned and cannot be imported",
            )
        if dest_rel == "behaviors.json":
            raise EngineError(
                "invalid_mapping",
                "behaviors.json is engine-owned and cannot be imported",
            )
        if dest_rel == "archive" or dest_rel.startswith("archive/"):
            if archive_nonempty:
                raise EngineError("archive_not_empty", "import refuses to overwrite a non-empty archive")
        src = srcdir / src_rel
        if not src.is_file():
            raise EngineError("missing_file", str(src))
        planned.append((src, dest_rel))

    if archive_nonempty:
        # even if mapping does not target archive/, refuse as specified
        # only when an archive overwrite would occur — already handled.
        pass

    tx = Transaction(datadir)
    imported = []
    for src, dest_rel in planned:
        raw = src.read_bytes()
        if dest_rel.endswith(".json"):
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                raise EngineError("invalid_json", "%s: %s" % (src, e))
            validate_imported_json(dest_rel, obj)
            tx.write_json(dest_rel, obj)
            if character_rel_is_character_file(dest_rel):
                _stage_new_personal_state(tx, paths, obj)
            if dest_rel == "pairs.json":
                _stage_new_pairs_state(tx, paths, obj)
        else:
            tx.write_bytes(dest_rel, raw)
        imported.append(dest_rel)
    hashes = tx.commit()
    return {"imported": imported}, hashes, None


def run_new_save(datadir, srcdir):
    """Build a fresh Day-1 dataset from character base archives.

    Copies operator character files, pair baselines, and optional world/day/
    seeds/preamble. Does not copy archive, work, history, log, params,
    appointments, perturbations, behaviors.json, timeline_state.json,
    or an open segment.
    Current values are initialised from baselines; ledgers contain only
    init rows. The behavior ledger is created empty. The timeline
    advancing switch is created on.
    """
    root = Path(datadir)
    if root.exists():
        try:
            if any(root.iterdir()):
                raise EngineError("datadir_not_empty", str(root))
        except FileNotFoundError:
            pass
    srcdir = Path(srcdir)
    if not srcdir.is_dir():
        raise EngineError("missing_file", str(srcdir))

    characters = _load_new_save_characters(srcdir)
    if not characters:
        raise EngineError(
            "missing_character_file",
            "srcdir has no characters/*.json",
        )
    pairs_doc = _load_new_save_pairs(srcdir)
    world = _load_new_save_world(srcdir, characters)
    day = _load_new_save_day(srcdir)
    seeds = _load_new_save_seeds(srcdir)
    preamble = _load_new_save_preamble(srcdir)

    root.mkdir(parents=True, exist_ok=True)
    tx = Transaction(root)
    tx.write_json("world.json", world)
    tx.write_json("day.json", day)
    tx.write_json("seeds.json", seeds)
    tx.write_json("pairs.json", pairs_doc)
    tx.write_text("rules/preamble.txt", preamble)
    tx.write_text("log/audit.jsonl", "")
    tx.mkdir("characters")
    tx.mkdir("archive")
    tx.mkdir("work")
    tx.mkdir("params")
    ids = []
    for character in characters:
        cid = str(character["id"])
        ids.append(cid)
        tx.write_json(relpath("characters", "%s.json" % cid), character)
        tx.write_json(
            relpath("params", "%s.json" % cid),
            initial_personal_state(character),
        )
    tx.write_json(relpath("params", "pairs.json"), initial_pairs_state(pairs_doc))
    tx.write_json("behaviors.json", empty_document())
    tx.write_json("timeline_state.json", default_timeline_state())
    hashes = tx.commit()
    return {
        "datadir": str(root),
        "characters": ids,
        "pairs": len(pairs_doc.get("pairs") or []),
    }, hashes, None


def run_params_record(datadir, record_path):
    """Engine-owned write path: append one ledger row and update current."""
    paths = Paths(datadir)
    _require_datadir(paths)
    record = read_json(record_path)
    kind = classify_params_record(record)
    ts = record.get("timestamp") or now_iso()
    tx = Transaction(datadir)
    if kind == "personal":
        cid = str(record["character_id"])
        state_path = paths.params_state(cid)
        if not state_path.is_file():
            raise EngineError("missing_file", str(state_path))
        state = apply_personal_record(read_json(state_path), record, timestamp=ts)
        validate_personal_state(state, character_id=cid)
        rel = relpath("params", "%s.json" % cid)
        tx.write_json(rel, state)
        hashes = tx.commit()
        return {
            "character_id": cid,
            "parameter": record["parameter"],
            "current": state["current"][record["parameter"]],
        }, hashes, None

    if paths.params_pairs.is_file():
        pairs_state = read_json(paths.params_pairs)
    else:
        pairs_state = initial_pairs_state({"pairs": []})
    pairs_state = apply_pair_record(pairs_state, record, timestamp=ts)
    validate_pairs_state(pairs_state)
    tx.write_json(relpath("params", "pairs.json"), pairs_state)
    hashes = tx.commit()
    src = str(record["from"])
    dst = str(record["to"])
    return {
        "from": src,
        "to": dst,
        "parameter": record["parameter"],
        "current": pairs_state["current"][src][dst][record["parameter"]],
    }, hashes, None


def _pair_constant_keys(paths):
    """(from, to, parameter) triples pinned in the pairs state, if any."""
    try:
        state = read_json(paths.params_pairs)
    except Exception:
        return set()
    if not isinstance(state, dict):
        return set()
    return pair_constant_keys(state.get("constants"))


def _abc_booking_mismatches(paths, current, facts):
    """Coerced-tier booking mismatches for a facts list, as strings.

    Same derivation as close (`_abc_close_derivation`): filed
    coerced_* tiers must equal the tiers derived from landed
    coordinates. Empty for legacy segments with no landed rows.
    """
    seg_id = str(current["segment_id"])
    landed_by_actor = _abc_landed_by_actor(paths, seg_id)
    if not landed_by_actor:
        return []
    table, _sha = abc_mod.load_table(paths.root)
    if table is None:
        return []
    filed = {}
    complete_actors = set()
    for fact in facts or []:
        if not isinstance(fact, dict):
            continue
        ftype = fact.get("type")
        if ftype in ("coerced_touch", "coerced_deep", "coerced_complete"):
            actor = fact.get("to") or fact.get("actor")
            if actor:
                filed.setdefault(str(actor), set()).add(ftype)
                if ftype == "coerced_complete":
                    complete_actors.add(str(actor))
    light_actors = {
        actor for actor, coords in landed_by_actor.items()
        if any(coord.get("light") for coord in coords)
    }
    bookable = {
        actor: coords for actor, coords in landed_by_actor.items()
        if actor not in light_actors
    }
    derived = abc_mod.booking_tiers(table, bookable, complete_actors)
    out = []
    for actor in sorted(set(derived) | set(filed)):
        want = set(derived.get(actor) or [])
        got = filed.get(actor) or set()
        if want != got:
            out.append(
                "coerced booking for %s filed %s does not match the "
                "tiers derived from landed coordinates %s"
                % (actor, sorted(got), sorted(want))
            )
    return out


def run_params_facts(datadir, facts_path):
    """Validate and store structured facts for the open segment.

    The file is the close-settlement input. A second write is
    `facts_exist`, unless the stored facts could never close
    (ABC booking mismatch against landed coordinates): those may be
    superseded, since booking is also validated here at intake so
    an unclosable facts document is never stored in the first
    place. The result names the clauses; it does not contain
    deltas.
    """
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    dest = paths.work_facts(seg_id)
    superseding = False
    if dest.is_file():
        try:
            stored_doc = read_json(dest)
            stored_facts = stored_doc.get("facts") if isinstance(stored_doc, dict) else None
        except Exception:
            stored_facts = None
        if not _abc_booking_mismatches(paths, current, stored_facts):
            raise EngineError("facts_exist", "facts already recorded for %s" % seg_id)
        superseding = True
    doc = read_json(facts_path)
    known = set(_all_characters(paths))
    threats = _load_threats(paths)
    threat_ids = [str(item.get("threat_id")) for item in threats if item.get("threat_id")]
    facts = validate_facts_document(
        doc,
        seg_id,
        known,
        threat_ids,
        _registration_context(paths, current),
        pair_constants=_pair_constant_keys(paths),
        participants=current.get("participants"),
    )
    claims = validate_claims(doc.get("claims"), known)
    mismatches = _abc_booking_mismatches(paths, current, facts)
    if mismatches:
        raise EngineError("abc_booking_mismatch", mismatches[0])
    prior = _load_prior_facts(paths)
    preview = preview_clauses(
        facts,
        prior,
        compute_shame_subjects={
            event["subject"] for event in _read_shame_events(paths, current)
        },
    )
    # `conclusive` is stamped for preview and for close. The pending file
    # stays operator input: close validates it again, and an operator
    # `conclusive` key remains `invalid_fact`.
    stored = {"segment_id": seg_id, "facts": _facts_without_engine_stamp(facts)}
    if claims:
        stored["claims"] = claims
    tx = Transaction(datadir)
    tx.write_json(relpath("work", seg_id, "facts.json"), stored)
    hashes = tx.commit()
    payload = {"segment_id": seg_id, "count": len(facts), "preview": preview}
    if superseding:
        payload["superseded_unclosable_facts"] = True
    if claims:
        payload["claims"] = len(claims)
    return payload, hashes, None


def _facts_without_engine_stamp(facts):
    """Copy facts for the pending file, dropping engine-stamped fields."""
    stored = []
    for fact in facts:
        item = dict(fact)
        if item.get("type") == "anomaly_registration":
            item.pop("conclusive", None)
        stored.append(item)
    return stored



def _chan_derive_stimulus(paths, current, doc):
    """v2.1: derive stimulus channels/duration/shame from landed coords.

    Filing form per grain: {id, subject, grain, duration_form,
    asleep, perceived}. Hand-filed channels in a v2.1 segment must
    equal the derived set. Returns (doc, derived_shame_events).
    """
    from engine.channels import DURATION_FORMS, group_channels, track_developed
    seg_id = str(current["segment_id"])
    beats = read_json_optional(paths.beats(seg_id)) or []
    landed_by_grain = {}
    tension_by_grain = {}
    presence_by_grain = {}
    for beat in beats:
        if not isinstance(beat, dict):
            continue
        g = beat.get("grain")
        rows = beat.get("landed")
        rows = rows if isinstance(rows, list) else ([rows] if isinstance(rows, dict) else [])
        landed_by_grain[g] = [r for r in rows if isinstance(r, dict) and r.get("b")]
        if beat.get("scene_tension") is not None:
            tension_by_grain[g] = beat["scene_tension"]
        if isinstance(beat.get("presence"), dict):
            presence_by_grain[g] = beat["presence"]
    table, _sha = abc_mod.load_table(paths.root)
    windows = {g: (s, e) for g, s, e in (_grain_windows(current) or [])}
    store = load_progression_store(paths.root)
    protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    track = (store.get("development_track") or {}).get(protagonist) or {}
    _track_cfg = config_mod.load_config(paths.root).get("development_track") or {}
    units = float(track.get("units", _track_cfg.get("initial", 0)) or 0)
    facts = []
    shame_events = []
    seen_grains = set()
    for raw in doc.get("facts") or []:
        if not isinstance(raw, dict):
            facts.append(raw)
            continue
        grain = raw.get("grain")
        if grain is None:
            # infer grain from offset
            off = float(raw.get("offset_min") or 0)
            for g, (s, e) in sorted(windows.items()):
                if s <= off < e:
                    grain = g
                    break
        rows = landed_by_grain.get(grain) or []
        if not rows:
            facts.append(raw)
            continue
        seen_grains.add(grain)
        channels = []
        acts = []
        for row in rows:
            rung = abc_mod.rung_of(table, row["a"], row["b"], row["c"]) if table else None
            tags = (rung or {}).get("tags") or {}
            if tags.get("min_development") and units < float(tags["min_development"]):
                raise EngineError(
                    "development_track_insufficient",
                    "grain %s rung requires development >= %s units, current %s units"
                    % (grain, tags["min_development"], units))
            for c in tags.get("stimulus_channels") or []:
                if c not in channels:
                    channels.append(dict(c))
            for act in tags.get("shame_acts") or []:
                if act not in acts:
                    acts.append(act)
        channels = group_channels(channels)
        fact = dict(raw)
        filed = fact.get("channels")
        if filed is not None:
            filed_set = {(c.get("stimulus"), c.get("channel")) for c in filed if isinstance(c, dict)}
            derived_set = {(c["stimulus"], c["channel"]) for c in channels}
            if filed_set != derived_set:
                raise EngineError(
                    "channel_derivation_mismatch",
                    "grain %s filed channels %s != derived %s from landed coordinate"
                    % (grain, sorted(filed_set), sorted(derived_set)))
        fact["channels"] = channels
        form = fact.pop("duration_form", None) or "sustained"
        if form not in DURATION_FORMS:
            raise EngineError("invalid_fact", "duration_form must be sustained/intermittent")
        fact.pop("grain", None)
        perceived = fact.pop("perceived", True)
        if grain in windows:
            start, end = windows[grain]
            fact.setdefault("offset_min", start)
            if "duration_min" not in fact:
                fact["duration_min"] = round((end - start) * DURATION_FORMS[form], 4)
        fact.setdefault("asleep", False)
        if grain in tension_by_grain:
            fact["scene_tension"] = tension_by_grain[grain]
        fact["track_developed"] = track_developed(units)
        facts.append(fact)
        if acts:
            presence = presence_by_grain.get(grain) or {}
            light = presence.get("light_count") or 0
            a = rows[0].get("a")
            scene = "public_unnoticed" if (a in ("A2", "A3") and light) else "private"
            shame_events.append({
                "id": "shame-g%s" % grain,
                "subject": str(fact.get("subject") or protagonist),
                "actor": str(rows[0].get("actor")),
                "grain": grain,
                "acts": acts,
                "scene": scene,
                "perceived": bool(perceived) and not fact.get("asleep"),
                "coordinate": {"a": rows[0]["a"], "b": rows[0]["b"], "c": rows[0]["c"]},
            })
    # landed grains with no filed fact: derive fact+shame (no silent gaps)
    for grain, rows in sorted(landed_by_grain.items(), key=lambda kv: kv[0] or 0):
        if not rows or grain in seen_grains or grain not in windows:
            continue
        sub = {"facts": [{"id": "derived-g%s" % grain, "type": "stimulus",
                          "subject": protagonist, "grain": grain,
                          "duration_form": "sustained", "asleep": False}]}
        # recurse one grain via same logic by temporary doc
        saved = landed_by_grain.copy()
        doc2, shame2 = _chan_derive_stimulus_grain(
            paths, current, sub["facts"][0], rows, table, windows,
            tension_by_grain, presence_by_grain, units)
        facts.append(doc2)
        shame_events.extend(shame2)
    out = dict(doc)
    out["facts"] = facts
    filed_shame = doc.get("shame_events")
    if filed_shame:
        derived_by_grain = {e["grain"]: e for e in shame_events}
        for e in filed_shame:
            d = derived_by_grain.get(e.get("grain"))
            if d and (set(e.get("acts") or []) != set(d["acts"]) or e.get("scene") != d["scene"]):
                raise EngineError(
                    "shame_derivation_mismatch",
                    "grain %s filed shame acts/scene != derived %s/%s"
                    % (e.get("grain"), d["acts"], d["scene"]))
        out["shame_events"] = filed_shame
    elif shame_events:
        out["shame_events"] = shame_events
    return out


def _chan_derive_stimulus_grain(paths, current, raw, rows, table, windows,
                               tension_by_grain, presence_by_grain, units):
    from engine.channels import DURATION_FORMS, group_channels, track_developed
    protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    grain = raw["grain"]
    channels, acts = [], []
    for row in rows:
        rung = abc_mod.rung_of(table, row["a"], row["b"], row["c"]) if table else None
        tags = (rung or {}).get("tags") or {}
        for c in tags.get("stimulus_channels") or []:
            if c not in channels:
                channels.append(dict(c))
        for act in tags.get("shame_acts") or []:
            if act not in acts:
                acts.append(act)
    start, end = windows[grain]
    fact = {"id": raw["id"], "type": "stimulus", "subject": protagonist,
            "channels": group_channels(channels), "asleep": False,
            "offset_min": start,
            "duration_min": round((end - start) * DURATION_FORMS["sustained"], 4),
            "track_developed": track_developed(units)}
    if grain in tension_by_grain:
        fact["scene_tension"] = tension_by_grain[grain]
    shame = []
    if acts:
        presence = presence_by_grain.get(grain) or {}
        light = presence.get("light_count") or 0
        scene = "public_unnoticed" if (rows[0].get("a") in ("A2", "A3") and light) else "private"
        shame.append({"id": "shame-g%s" % grain, "subject": protagonist,
                      "actor": str(rows[0].get("actor")), "grain": grain,
                      "acts": acts, "scene": scene, "perceived": True,
                      "coordinate": {"a": rows[0]["a"], "b": rows[0]["b"], "c": rows[0]["c"]}})
    return fact, shame


def run_params_stimulus(datadir, stimulus_path):
    """File (or re-file) the open segment's stimulus facts and claims.

    Generation-time intake for the V3 calculator: the executor that
    authors the steps files the stimulus spans it scripted, and the
    filing immediately runs the calculator over the open segment and
    stores compute.json, so an unreachable scripted outcome surfaces
    at generation, not at close. Re-filing replaces the previous
    stimulus document; settlement facts keep their one-shot rule.
    """
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    # User ruling 2026-11-27 (body-score mechanism): during the beat
    # layer (`directed`) each beat files its adopted path's stimulus
    # spans and reads the current pleasure value to set the beat
    # target, so `directed` is an allowed stage here. Re-filing still
    # replaces the document wholesale and recomputes immediately;
    # filing at `scripted` still regresses the record to `beaten`.
    pipe_record = _pipeline_require(
        paths, seg_id, ("directed", "beaten", "scripted"), "params stimulus"
    )
    doc = read_json(stimulus_path)
    require_object(doc, "stimulus", code="invalid_fact")
    if (current.get("basis") or {}).get("param_version") in ("2.1", "2.2"):
        for _claim in doc.get("claims") or []:
            if isinstance(_claim, dict) and _claim.get("kind") == "peak_at":
                raise EngineError(
                    "claim_abolished",
                    "peak_at claims are abolished in v2.1; peaks are "
                    "derived by compute and scripted from the derivation")
        doc = _chan_derive_stimulus(paths, current, doc)
    characters = _all_characters(paths)
    threats = _load_threats(paths)
    threat_ids = [
        str(item.get("threat_id"))
        for item in threats
        if item.get("threat_id")
    ]
    facts = validate_facts_document(
        {"segment_id": seg_id, "facts": doc.get("facts")},
        seg_id,
        set(characters),
        threat_ids,
        _registration_context(paths, current),
        pair_constants=_pair_constant_keys(paths),
        participants=current.get("participants"),
    )
    for fact in facts:
        if fact.get("type") != "stimulus":
            raise EngineError(
                "invalid_fact",
                "stimulus filing accepts stimulus facts only, got %s"
                % fact.get("type"),
            )
    shame_events = validate_shame_events(
        doc.get("shame_events"),
        set(characters),
        participants=current.get("participants"),
    )
    # Per-beat shame declaration contract (2026-12-17, D25-T6): the
    # shame trajectory a beat certification reads is built from the
    # events filed BEFORE that certification, so an event for grain
    # g must be filed before grain g+1 certifies. `shame_declared_
    # through` is the executor's explicit coverage statement ("events
    # through this grain are complete, possibly none"); once a later
    # grain has certified, events for earlier grains are locked —
    # adding, removing or changing them would retroactively move a
    # trajectory already adjudicated against.
    declared_through = doc.get("shame_declared_through")
    if declared_through is not None and (
        type(declared_through) is not int or declared_through < 0
    ):
        raise EngineError(
            "invalid_fact",
            "shame_declared_through must be a non-negative grain number",
        )
    _certified = [
        g for g in ((pipe_record or {}).get("beats_certified") or [])
        if type(g) is int
    ]
    if _certified:
        _locked_before = max(_certified)
        _stored_doc = read_json_optional(paths.work_stimulus(seg_id)) or {}
        _stored_events = {
            str(e.get("id")): e
            for e in (_stored_doc.get("shame_events") or [])
            if isinstance(e, dict)
            and type(e.get("grain")) is int
            and e["grain"] < _locked_before
        }
        _new_events = {
            str(e.get("id")): e
            for e in shame_events
            if type(e.get("grain")) is int and e["grain"] < _locked_before
        }
        if _new_events != _stored_events:
            raise EngineError(
                "shame_event_locked",
                "shame events for grains before %s are locked by beat "
                "certification; file each grain's shame events before "
                "certifying the next grain" % _locked_before,
            )
        _stored_declared = _stored_doc.get("shame_declared_through")
        if (
            type(_stored_declared) is int
            and declared_through is not None
            and declared_through < _stored_declared
        ):
            raise EngineError(
                "shame_event_locked",
                "shame_declared_through may not regress below %s"
                % _stored_declared,
            )
    shame_ids = {event["id"] for event in shame_events}
    for fact in facts:
        if str(fact.get("id")) in shame_ids:
            raise EngineError(
                "invalid_fact",
                "id %s is used by both a stimulus fact and a shame event"
                % fact.get("id"),
            )
    for fact in facts:
        duration = float(fact.get("duration_min") or 0)
        if duration <= 0:
            raise EngineError(
                "invalid_fact",
                "stimulus fact %s needs a positive duration_min" % fact.get("id"),
            )
        if "offset_min" in fact and float(fact.get("offset_min") or 0) < 0:
            raise EngineError(
                "invalid_fact",
                "stimulus fact %s has a negative offset_min" % fact.get("id"),
            )
    claims = validate_claims(doc.get("claims"), set(characters))
    for claim in claims:
        if str(claim.get("id")) in shame_ids:
            raise EngineError(
                "invalid_claim",
                "id %s is used by both a claim and a shame event"
                % claim.get("id"),
            )
    facts_path = paths.work_facts(seg_id)
    if facts_path.is_file():
        filed = read_json(facts_path)
        filed_ids = {str(fact.get("id")) for fact in filed.get("facts") or []}
        for fact in facts:
            if str(fact.get("id")) in filed_ids:
                raise EngineError(
                    "invalid_fact",
                    "fact id %s already used by the facts document"
                    % fact.get("id"),
                )
        for event_id in shame_ids:
            if event_id in filed_ids:
                raise EngineError(
                    "invalid_fact",
                    "shame event id %s already used by the facts document"
                    % event_id,
                )
        filed_claim_ids = {
            str(claim.get("id")) for claim in filed.get("claims") or []
        }
        for claim in claims:
            if str(claim.get("id")) in filed_claim_ids:
                raise EngineError(
                    "invalid_claim",
                    "claim id %s already used by the facts document"
                    % claim.get("id"),
                )
    if shame_events:
        # Perception gate cross-check before anything is written:
        # a perceived=true declaration for a grain whose computed
        # spans are all asleep is refused here, and again at close.
        _pv = (current.get("basis") or {}).get("param_version")
        preview = compute_sequence(
            facts,
            apply_development(characters, _load_progression(paths),
                              param_version=_pv),
            _load_personal_states(paths),
            claims,
            shame_events=shame_events,
            pairs_state=_pairs_with_insiders(paths),
            grain_windows=_grain_windows(current),
            param_version=_pv,
        )
        check_shame_perception(
            shame_events, facts, preview["spans"], _grain_windows(current)
        )
    stored = {"segment_id": seg_id, "facts": _facts_without_engine_stamp(facts)}
    if claims:
        stored["claims"] = claims
    if shame_events:
        stored["shame_events"] = shame_events
    if declared_through is not None:
        stored["shame_declared_through"] = declared_through
    tx = Transaction(datadir)
    tx.write_json(relpath("work", seg_id, "stimulus.json"), stored)
    tx.commit()
    result = _compute_open_segment(paths, current)
    tx = Transaction(datadir)
    tx.write_json(
        relpath("work", seg_id, "compute.json"), _compute_document(seg_id, result)
    )
    hashes = tx.commit()
    payload = _compute_payload(seg_id, result)
    payload["count"] = len(facts)
    payload["claims_filed"] = len(claims)
    if pipe_record is not None and pipe_record.get("stage") == "scripted":
        # Re-filing stimulus after scripting invalidates the
        # installed steps' landings: the segment returns to the
        # beaten stage and the steps must be re-installed
        # against the new compute.
        tx = Transaction(datadir)
        _pipeline_advance(tx, paths, seg_id, pipe_record, "beaten")
        tx.commit()
    return payload, hashes, None


def run_params_checksum(datadir, character_id):
    """Print the params checksum a replan `state_ref` must carry.

    The checksum binds a replan record to the character's current
    parameter values; until this outlet existed, executors had to
    recompute it from engine internals.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    state_path = paths.params_state(character_id)
    if not state_path.is_file():
        raise EngineError(
            "params_state_missing", "params/%s.json is missing" % character_id
        )
    state = read_json(state_path)
    current = state.get("current") if isinstance(state, dict) else None
    if not isinstance(current, dict):
        raise EngineError(
            "params_state_missing", "params/%s.json has no current" % character_id
        )
    return (
        {
            "character_id": character_id,
            "params_checksum": params_current_checksum(current),
        },
        None,
        None,
    )


def run_params_willingness(datadir, request_path):
    """Compute one willingness ledger from current parameter state.

    Read-only. The actor's base_attitude and citations are the only manual
    inputs. Pair terms use the directed current toward `initiator`.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    request = parse_willingness_request(read_json(request_path))
    actor = request["actor"]
    if not paths.character(actor).is_file():
        raise EngineError("missing_character_file", "missing character file %s" % actor)
    state_path = paths.params_state(actor)
    if not state_path.is_file():
        raise EngineError(
            "params_state_missing",
            "params/%s.json is missing" % actor,
        )
    state = read_json(state_path)
    current = state.get("current") if isinstance(state, dict) else None
    if not isinstance(current, dict):
        raise EngineError("params_state_missing", "params/%s.json has no current" % actor)
    personal_states = {actor: state}
    pairs_state = _load_pairs_state(paths)
    currents = currents_from_states([actor], personal_states, pairs_state)
    personal = currents["personal"][actor]
    initiator = request["initiator"]
    if initiator is None:
        obedience = None
        intimacy = None
        cell = None
    else:
        cell = pair_cell(currents, actor, initiator) or {
            "obedience": 0,
            "intimacy": 0,
            "suspicion": 0,
        }
        obedience = cell.get("obedience", 0)
        intimacy = cell.get("intimacy", 0)
    result = ledger(
        base_attitude=request["base_attitude"],
        personal=personal,
        obedience=obedience,
        intimacy=intimacy,
        intimate=request["intimate"],
        in_progress=request["in_progress"],
        task_or_remedy=request["task_or_remedy"],
    )
    payload = public_ledger(result, executed=request["executed"])
    payload["actor"] = actor
    payload["initiator"] = initiator
    payload["kind"] = request["kind"]
    payload["citations"] = request["citations"]
    payload["effects"] = effect_profile(personal)
    if initiator is not None:
        suspicion = 0 if cell is None else cell.get("suspicion", 0)
        payload["pair"] = {
            "from": actor,
            "to": initiator,
            "current": {
                "obedience": obedience,
                "intimacy": intimacy,
                "suspicion": suspicion,
            },
            "bands": pair_bands(intimacy, suspicion),
        }
    if request["kind"] == "command":
        payload["delay"] = command_delay(obedience)
    return payload, None, None


PROLONG_BASES = (20, 40, 60, 80, 100)
PROLONG_PASS = 60
PROLONG_CAP_MINUTES = 120


def _prolong_contact_landed(paths, seg_id, actor=None):
    """True when a certified beat of this segment landed contact.

    The boost gate (v1.84): the protagonist libido may enter the actor's prolong
    computation only when he can perceive the protagonist state — operationally,
    when this segment's certified beats already landed contact (an
    adopted path with a landed extent). A segment of pure detention
    or talk gives the actor nothing to perceive and the boost is 0.
    """
    beats_path = paths.beats(seg_id)
    if not beats_path.is_file():
        return False
    beats = read_json_optional(beats_path)
    if not isinstance(beats, list):
        return False
    table, _sha = abc_mod.load_table(paths.root)
    for record in beats:
        if not isinstance(record, dict):
            continue
        # v1.87 root fix: landed_extent is stamped on the beat record
        # (schema._finalize_extent_descent), never on the adopted path
        # row — the v1.84 gate read the path row and was always False,
        # so the the protagonist-libido boost never fired. ABC beats carry the
        # landed coordinate; its contact tag is the same fact.
        extent = record.get("landed_extent")
        if isinstance(extent, (int, float)) and not isinstance(extent, bool):
            if extent > 0:
                return True
        if table is not None:
            for landed in ignition_mod.landed_rows(record):
                if actor is not None and str(landed.get("actor")) != str(actor):
                    continue
                rung = abc_mod.rung_of(
                    table, landed.get("a"), landed.get("b"), landed.get("c")
                )
                if rung is not None and rung["tags"]["contact"] != "none":
                    return True
    return False


def run_params_prolong(datadir, segment_id, actor, base, declarations=None):
    """Prolong judgment for the open segment (v1.84).

    Called once per segment, after the last grain's beats are
    certified and before segment script. The executor declares the
    main actor's prolong base attitude from the actor's seat; the engine
    recomputes the total with the standard willingness term shapes
    (the actor's libido term, the dominant pair term) plus the protagonist-libido boost,
    gated on the actor's having perceived the protagonist state through landed contact
    this segment. Total >= 60 fires: the segment's end moves by
    round(120 * dominant / 100) minutes, truncated at the day's
    configured hard node (config.hard_node_time), when set.
    The axis consequence (re-cutting the un-elapsed remainder) is the
    caller's duty; this command reports the segments whose start the
    new end overruns.
    """
    from datetime import timedelta

    paths = Paths(datadir)
    _require_datadir(paths)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    if segment_id is not None and str(segment_id) != seg_id:
        raise EngineError(
            "invalid_prolong",
            "--segment-id %s is not the open segment %s" % (segment_id, seg_id),
        )
    # v1.91: several diced actors may each declare a base attitude;
    # the engine computes every total and the highest decides the
    # prolongation. `declarations` is [(actor, base), ...]; the
    # single --actor/--base form is the one-declaration case.
    if declarations:
        declared = [(str(a), b) for a, b in declarations]
    else:
        declared = [(str(actor), base)]
    participants = [str(p) for p in current.get("participants") or []]
    for decl_actor, decl_base in declared:
        if decl_actor not in participants:
            raise EngineError(
                "invalid_prolong",
                "%s is not a participant of segment %s" % (decl_actor, seg_id),
            )
        if decl_base not in PROLONG_BASES:
            raise EngineError(
                "invalid_prolong", "base must be one of %s" % (PROLONG_BASES,)
            )
    record = _pipeline_require(paths, seg_id, ("beaten",), "params prolong")
    if record is None and current.get("steps"):
        raise EngineError(
            "invalid_prolong",
            "segment %s already has steps installed; prolong is judged "
            "before segment script" % seg_id,
        )
    if isinstance(current.get("prolong"), dict):
        raise EngineError(
            "invalid_prolong", "segment %s already carries a prolong record" % seg_id
        )

    personal_states = _load_personal_states(paths)
    pairs_state = _load_pairs_state(paths)
    ids = [str(p) for p in current.get("participants") or []]
    currents = currents_from_states(ids, personal_states, pairs_state)
    protagonist_id = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    protagonist_personal = currents["personal"].get(protagonist_id) or {}
    protagonist_libido = int(protagonist_personal.get("libido") or 0)
    declaration_rows = []
    for decl_actor, decl_base in declared:
        actor_personal = currents["personal"].get(decl_actor) or {}
        actor_libido = int(actor_personal.get("libido") or 0)
        if actor_libido >= 80:
            libido_term = 15
        elif actor_libido >= 60:
            libido_term = 10
        else:
            libido_term = 0
        cell = pair_cell(currents, protagonist_id, decl_actor) or {"obedience": 0, "intimacy": 0}
        obedience = int(cell.get("obedience") or 0)
        intimacy = int(cell.get("intimacy") or 0)
        if obedience >= intimacy:
            dominant_name, dominant_value = "obedience", obedience
            dominant_tenths = (obedience - 50) * 4
        else:
            dominant_name, dominant_value = "intimacy", intimacy
            dominant_tenths = (intimacy - 50) * 2
        contact = _prolong_contact_landed(paths, seg_id, decl_actor)
        boost_tenths = max(0, (protagonist_libido - 50) * 2) if contact else 0
        total_tenths = (
            int(decl_base) * 10 + libido_term * 10 + dominant_tenths + boost_tenths
        )
        declaration_rows.append(
            {
                "actor": decl_actor,
                "base": int(decl_base),
                "total": total_tenths / 10.0,
                "dominant": {"parameter": dominant_name, "value": dominant_value},
                "terms": {
                    "libido_term": libido_term,
                    "dominant_term": dominant_tenths / 10.0,
                    "protagonist_libido_boost_term": boost_tenths / 10.0,
                    "contact_landing": contact,
                },
            }
        )
    winner = max(declaration_rows, key=lambda row: row["total"])
    actor = winner["actor"]
    base = winner["base"]
    total = winner["total"]
    dominant_name = winner["dominant"]["parameter"]
    dominant_value = winner["dominant"]["value"]
    libido_term = winner["terms"]["libido_term"]
    dominant_tenths = int(round(winner["terms"]["dominant_term"] * 10))
    boost_tenths = int(round(winner["terms"]["protagonist_libido_boost_term"] * 10))
    contact = winner["terms"]["contact_landing"]
    fired = total >= PROLONG_PASS
    minutes = int(round(PROLONG_CAP_MINUTES * dominant_value / 100.0)) if fired else 0

    day = read_json(paths.day)
    end_dt = parse_iso8601(current["end"])
    applied = minutes
    capped = False
    if fired and minutes > 0:
        for seg in day.get("segments") or []:
            if str(seg.get("id")) == seg_id:
                continue
            start = seg.get("start")
            if not isinstance(start, str):
                continue
            try:
                start_dt = parse_iso8601(start)
            except Exception:
                continue
            if start_dt <= end_dt:
                continue
            _hard_node = config_mod.load_config(paths.root).get("hard_node_time")
            if _hard_node and start[11:16] == str(_hard_node):
                cap = int((start_dt - end_dt).total_seconds() // 60)
                if cap < applied:
                    applied = max(0, cap)
                    capped = True
                break
    prolong = {
        "actor": actor,
        "base": int(base),
        "declarations": declaration_rows,
        "total": total,
        "fired": fired,
        "minutes": minutes,
        "applied_minutes": applied,
        "capped_by_hard_node": capped,
        "dominant": {"parameter": dominant_name, "value": dominant_value},
        "terms": {
            "libido_term": libido_term,
            "dominant_term": dominant_tenths / 10.0,
            "protagonist_libido_boost_term": boost_tenths / 10.0,
            "contact_landing": contact,
        },
    }
    affected = []
    if applied > 0:
        new_end = end_dt + timedelta(minutes=applied)
        new_end_text = new_end.isoformat()
        current["end"] = new_end_text
        current["prolong"] = prolong
        for seg in day.get("segments") or []:
            if str(seg.get("id")) == seg_id:
                seg["end"] = new_end_text
                continue
            start = seg.get("start")
            if isinstance(start, str):
                try:
                    if end_dt < parse_iso8601(start) < new_end:
                        affected.append(str(seg.get("id")))
                except Exception:
                    pass
        day["version"] = int(day.get("version") or 0) + 1
        tx = Transaction(datadir)
        tx.write_json("segment_current.json", current)
        tx.write_json("day.json", day)
        hashes = tx.commit()
    else:
        current["prolong"] = prolong
        tx = Transaction(datadir)
        tx.write_json("segment_current.json", current)
        hashes = tx.commit()
    payload = dict(prolong)
    payload["segment_id"] = seg_id
    payload["affected_segments"] = affected
    if applied > 0:
        payload["new_end"] = current["end"]
    return payload, hashes, None


def run_params_precheck(datadir):
    """Run the V3 calculator and claim gate for the open segment.

    The engine result is always a payload with `passed`. Failed claims
    are findings; close is the command that refuses to commit.
    """
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    result = _compute_open_segment(paths, current)
    stored = _compute_document(seg_id, result)
    tx = Transaction(datadir)
    tx.write_json(relpath("work", seg_id, "compute.json"), stored)
    hashes = tx.commit()
    return _compute_payload(seg_id, result), hashes, None



# --- Clothing system (v1.97, master Q19/Q6) -------------------------
# Armed per character once world state carries clothing_layers (set
# by `clothing register-weather`).  Datasets/persons without layers
# keep the legacy free-text clothing cell untouched.

def _clothing_world_layers(world, pid):
    row = ((world or {}).get("characters") or {}).get(pid) or {}
    layers = row.get("clothing_layers")
    return layers if isinstance(layers, dict) else None


def _clothing_date(paths, current=None):
    day = read_json_optional(paths.day) or {}
    if day.get("date"):
        return str(day["date"])
    if current and current.get("start"):
        return str(current["start"])[:10]
    return None


def _clothing_section(paths, current, viewer=None):
    """Clothing reading surface.

    Director layer (viewer=None): every participant's full layers.
    Derivation package (viewer=cid): own full layers, others outer
    only plus inner layers turned visible to the viewer today.
    Returns None when nobody in the segment is armed.
    """
    world = read_json_optional(paths.world) or {}
    participants = [str(x) for x in (current.get("participants") or [])]
    armed = {pid: _clothing_world_layers(world, pid) for pid in participants}
    if not any(armed.values()):
        return None
    weather_doc = clothing_mod.load_weather(paths.root)
    date_str = _clothing_date(paths, current)
    if viewer is None:
        return {
            "weather": (weather_doc or {}).get("current"),
            "layers": {pid: copy.deepcopy(armed[pid]) for pid in participants},
        }
    others = {}
    for pid in participants:
        if pid == viewer or armed[pid] is None:
            continue
        visible = clothing_mod.visibility_for(weather_doc, date_str, viewer, pid)
        others[pid] = clothing_mod.visible_view(armed[pid], visible)
    return {
        "weather": (weather_doc or {}).get("current"),
        "self": copy.deepcopy(armed.get(viewer)),
        "others_visible": others,
    }


def _clothing_leak_check(paths, current, viewer, text, what):
    """Reject text naming another participant's inner-layer item
    that is not visible to the viewer today (clothing_leak)."""
    if not text:
        return
    world = read_json_optional(paths.world) or {}
    weather_doc = clothing_mod.load_weather(paths.root)
    date_str = _clothing_date(paths, current)
    for pid in [str(x) for x in (current.get("participants") or [])]:
        if pid == viewer:
            continue
        layers = _clothing_world_layers(world, pid)
        if not layers:
            continue
        visible = clothing_mod.visibility_for(weather_doc, date_str, viewer, pid)
        for layer, name in clothing_mod.inner_item_names(layers).items():
            if layer in visible:
                continue
            if name and name in text:
                raise EngineError(
                    "clothing_leak",
                    "%s names %s's %s item %r, which is not visible to %s "
                    "(inner layers are data-invisible until a declared "
                    "inner_visible basis turns them visible)"
                    % (what, pid, layer, name, viewer),
                )


def run_clothing_register_weather(datadir, payload):
    """Register the day's weather and program-select outfits.

    Payload {date, high, low, precip_prob, code, source, overrides?}.
    ``source="fallback"`` with no numbers uses the wardrobe seasonal
    table.  ``overrides`` {cid: layers} records established facts
    (stock correction) instead of the program selection for that
    person; overrides are validated and derived like any layers.
    Writes weather.json, every armed person's world clothing_layers
    + derived clothing text, and stamps protagonist compartments.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    wardrobe = clothing_mod.load_wardrobe(paths.root)
    if wardrobe is None:
        raise EngineError("wardrobe_invalid", "no wardrobe.json in dataset")
    require_object(payload, "weather payload", code="clothing_invalid")
    date_str = payload.get("date")
    if not isinstance(date_str, str) or len(date_str) != 10:
        raise EngineError("clothing_invalid", "weather payload needs date YYYY-MM-DD")
    source = payload.get("source") or "open-meteo"
    if payload.get("high") is None and source == "fallback":
        record = clothing_mod.seasonal_fallback(wardrobe, date_str)
    else:
        for field in ("high", "low"):
            if not isinstance(payload.get(field), (int, float)):
                raise EngineError(
                    "clothing_invalid", "weather payload needs numeric %s" % field
                )
        record = {
            "date": date_str,
            "high": payload["high"],
            "low": payload["low"],
            "precip_prob": payload.get("precip_prob"),
            "code": payload.get("code"),
            "source": source,
        }
    band = clothing_mod.band_for_high(record["high"])
    record["band"] = band
    record["band_name"] = clothing_mod.band_name(band)
    precip = isinstance(record.get("precip_prob"), (int, float)) and record["precip_prob"] >= 50
    record["precip"] = precip

    weather_doc = clothing_mod.load_weather(paths.root) or {}
    outfits_by_date = weather_doc.get("outfits") or {}
    # Yesterday's outer combinations (latest earlier date on record)
    # arm the no-repeat rule for daily-variation persons.
    earlier = [d for d in outfits_by_date if d < date_str]
    yesterday = outfits_by_date[max(earlier)] if earlier else {}
    overrides = payload.get("overrides") or {}
    require_object(overrides, "weather overrides", code="clothing_invalid")

    world = read_json(paths.world)
    if not isinstance(world.get("characters"), dict):
        world["characters"] = {}
    outfits = {}
    labels = {}
    for cid in sorted((wardrobe.get("persons") or {}).keys()):
        if cid in overrides:
            layers = copy.deepcopy(overrides[cid])
            clothing_mod.validate_layers(layers, what="overrides.%s" % cid)
            label = "existing_fact_correction"
        else:
            y_outer = None
            if isinstance(yesterday.get(cid), dict):
                y_outer = clothing_mod.outer_combo(yesterday[cid])
            layers, label = clothing_mod.select_outfit(
                wardrobe, cid, date_str, band, precip=precip,
                yesterday_outer=y_outer,
            )
        if layers is None:
            continue
        outfits[cid] = layers
        labels[cid] = label
        row = world["characters"].setdefault(cid, {})
        row["clothing_layers"] = copy.deepcopy(layers)
        row["clothing"] = clothing_mod.derive_clothing_text(layers)
    unknown_overrides = [c for c in overrides if c not in outfits]
    if unknown_overrides:
        raise EngineError(
            "clothing_invalid",
            "overrides name persons outside the wardrobe: %s" % unknown_overrides,
        )
    outfits_by_date[date_str] = outfits
    weather_doc["current"] = record
    weather_doc["outfits"] = outfits_by_date
    weather_doc.setdefault("visibility", {})
    # Visibility resets daily: keep only today's rows.
    weather_doc["visibility"] = {
        d: rows for d, rows in weather_doc["visibility"].items() if d >= date_str
    }
    history = [r for r in (weather_doc.get("history") or []) if r.get("date") != date_str]
    history.append(record)
    weather_doc["history"] = sorted(history, key=lambda r: r["date"])

    tx = Transaction(datadir)
    tx.write_json("weather.json", weather_doc)
    tx.write_json("world.json", world)
    # Stamp protagonist compartments with their own full layers.
    for cid in config_mod.layer_characters(paths.root):
        cpath = paths.protagonist_compartment(cid)
        if cpath.is_file() and cid in outfits:
            record_c = read_json(cpath)
            if isinstance(record_c, dict):
                record_c["clothing_layers"] = copy.deepcopy(outfits[cid])
                # The program changed the clothing text cell, so the
                # cockpit's world_state clothing refs rebind to the
                # derived text instead of going stale.
                situation = record_c.get("current_situation") or {}
                for ref in situation.get("fact_refs") or []:
                    if (
                        isinstance(ref, dict)
                        and ref.get("kind") == "world_state"
                        and ref.get("part") == "clothing"
                        and ref.get("character_id") in outfits
                    ):
                        ref["digest"] = sha256_text(
                            clothing_mod.derive_clothing_text(
                                outfits[ref["character_id"]]
                            )
                        )
                tx.write_json(relpath("compartments", "%s.json" % cid), record_c)
    hashes = tx.commit()
    return {
        "weather": record,
        "outfits": {
            cid: {
                "label": labels[cid],
                "clothing": clothing_mod.derive_clothing_text(outfits[cid]),
                "clothing_layers": outfits[cid],
            }
            for cid in sorted(outfits)
        },
    }, hashes, None


def run_clothing_show(datadir, character_id=None):
    paths = Paths(datadir)
    _require_datadir(paths)
    world = read_json_optional(paths.world) or {}
    weather_doc = clothing_mod.load_weather(paths.root) or {}
    rows = {}
    for cid, row in sorted((world.get("characters") or {}).items()):
        if character_id and cid != character_id:
            continue
        if isinstance(row, dict) and isinstance(row.get("clothing_layers"), dict):
            rows[cid] = {
                "clothing": row.get("clothing"),
                "clothing_layers": row["clothing_layers"],
            }
    return {"weather": weather_doc.get("current"), "clothing": rows}, {}, None


def _enforce_day_refresh_gate(paths, day, opening_id):
    """v1.80 hard gate: a day whose seam has passed must refresh every
    character before its first segment opens.

    Armed only when world.json carries `day_refresh_gate_from` and the
    day's date has reached it — pre-v1.80 datasets and the in-flight
    day at landing time are exempt by construction.
    """
    world = read_json_optional(paths.world) or {}
    gate_from = world.get("day_refresh_gate_from")
    if not gate_from:
        return
    date = day.get("date") if isinstance(day, dict) else None
    if not date or str(date) < str(gate_from):
        return
    segments = [s for s in (day.get("segments") or []) if isinstance(s, dict)]
    if not segments or segments[0].get("id") != opening_id:
        return
    missing = []
    if paths.characters.is_dir():
        for path in sorted(paths.characters.glob("*.json")):
            if not path.is_file():
                continue
            character = read_json(path)
            if isinstance(character, dict) and character.get("refreshed_at") != date:
                missing.append(path.stem)
    if missing:
        raise EngineError(
            "day_refresh_missing",
            "day %s opens before a day_refresh was submitted for: %s"
            % (date, ", ".join(missing)),
        )
    # v1.97 clothing: the day's weather must be registered (and
    # outfits program-selected) at the day-refresh seam before the
    # first segment opens, whenever the dataset carries a wardrobe.
    if clothing_mod.load_wardrobe(paths.root) is not None:
        weather_doc = clothing_mod.load_weather(paths.root) or {}
        current_weather = weather_doc.get("current") or {}
        if current_weather.get("date") != date:
            raise EngineError(
                "weather_missing",
                "day %s opens before its weather was registered "
                "(clothing register-weather at the day-refresh seam; "
                "registered date=%s)" % (date, current_weather.get("date")),
            )


def _abc_ctx(paths, segment=None):
    """ABC adjudication context for one segment, or None (legacy).

    Insiders are the segment-start registry: a segment stamped at
    open carries basis.abc.insiders_at_open and recomputation uses
    that frozen list, so a segment-end insider conversion never
    rewrites the A classes of the segment that earned it.
    """
    table, sha = abc_mod.load_table(paths.root)
    if table is None:
        return None
    basis = {}
    if isinstance(segment, dict) and isinstance(segment.get("basis"), dict):
        basis = segment["basis"]
    stamp = basis.get("abc") if isinstance(basis.get("abc"), dict) else {}
    insiders = stamp.get("insiders_at_open")
    if not isinstance(insiders, list):
        insiders = abc_mod.load_insiders(paths.root)
    light_range = basis.get("abc_light_range") or stamp.get("light_range")
    store = load_progression_store(paths.root)
    segment = segment if isinstance(segment, dict) else {}
    escalated_actors = ignition_mod.escalated_actor_set(segment)
    for actor in ignition_mod.task_actors(segment):
        if actor not in escalated_actors:
            escalated_actors.append(actor)
    actor_ceilings = {}
    direction = segment.get("direction") if isinstance(segment.get("direction"), dict) else {}
    for row in direction.get("actors") or []:
        if not isinstance(row, dict) or not row.get("actor"):
            continue
        cols = {}
        for a, col in (row.get("abc_columns") or {}).items():
            if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int):
                cols[str(a)] = col["b_ceiling"]
        if cols:
            actor_ceilings[str(row["actor"])] = cols
    return {
        "table": table,
        "table_sha256": sha,
        "insiders": [str(i) for i in insiders],
        "light_range": light_range,
        "coordinates": store.get("coordinates") or {},
        "escalated_actors": escalated_actors,
        "actor_ceilings": actor_ceilings,
        # v1.99: contest/paving regime stamped at segment open;
        # segments without the stamp keep the legacy form.
        "contest_version": basis.get("contest_version"),
        "param_version": basis.get("param_version"),
    }


def _seed_contest_state(paths, seg_id, abc_ctx, before_grain):
    """Seed paving state from prior certified grains' contest
    rows for single-beat certification / precheck. Whole-segment
    validation seeds nothing and replays from grain 1."""
    if not isinstance(abc_ctx, dict):
        return abc_ctx
    if abc_ctx.get("contest_version") != "1.99":
        return abc_ctx
    seed = {}
    stored = read_json_optional(paths.beats(seg_id)) or []
    for record in sorted(
        (r for r in stored if isinstance(r, dict)),
        key=lambda r: r.get("grain") or 0,
    ):
        if (record.get("grain") or 0) >= before_grain:
            continue
        landed = record.get("landed")
        rows = landed if isinstance(landed, list) else (
            [landed] if isinstance(landed, dict) else [])
        by_actor = {
            str(r.get("actor")): r for r in rows if isinstance(r, dict)
        }
        for row in record.get("contest") or []:
            if not isinstance(row, dict) or not row.get("actor"):
                continue
            actor = str(row["actor"])
            landed_row = by_actor.get(actor)
            if landed_row is not None and "to_c" in row:
                seed["%s|%s|%s" % (actor, landed_row.get("a"),
                                    landed_row.get("b"))] = row["to_c"]
            if "to_s" in row:
                seed["%s|S" % actor] = row["to_s"]
    abc_ctx["contest_seed"] = seed
    return abc_ctx


def _abc_landed_by_actor(paths, seg_id):
    """{actor: [landed coordinates]} from certified beats."""
    beats = read_json_optional(paths.beats(seg_id))
    out = {}
    if not isinstance(beats, list):
        return out
    for record in beats:
        if not isinstance(record, dict):
            continue
        for landed in ignition_mod.landed_rows(record):
            if landed.get("actor"):
                coord = {"a": landed["a"], "b": landed["b"], "c": landed["c"]}
                if landed.get("light"):
                    coord["light"] = True
                out.setdefault(str(landed["actor"]), []).append(coord)
    return out


def _abc_cell_excerpt(table, a, b, c_cap=None):
    cell = abc_mod.cell_of(table, a, b)
    rungs = [r["name"] for r in cell["rungs"]]
    if isinstance(c_cap, int):
        rungs = rungs[: max(0, c_cap) + 1]
    return {
        "name": cell["name"],
        "class": cell["class"],
        "top_c": len(cell["rungs"]) - 1,
        "rungs": rungs,
    }


def _abc_table_excerpt(table, spec=None):
    """Cell index for input packs, sliced per recipient.

    spec None = whole table (fallback when the reachable slice
    cannot be determined, e.g. user_task direction). Otherwise
    spec maps A key -> {"b_lo", "b_hi", "c_cap"}: only those A
    columns, B cells b_lo..b_hi, each cell's rungs truncated at
    c_cap (None = the cell's own top).
    """
    excerpt = {}
    for a in abc_mod.A_KEYS:
        if spec is None:
            b_lo, b_hi, c_cap = 0, abc_mod.max_b(table, a), None
        else:
            row = spec.get(a)
            if not isinstance(row, dict):
                continue
            b_lo = max(0, int(row.get("b_lo") or 0))
            b_hi = min(abc_mod.max_b(table, a), int(row.get("b_hi") or 0))
            c_cap = row.get("c_cap")
        cells = {}
        for b in range(b_lo, b_hi + 1):
            cells[str(b)] = _abc_cell_excerpt(table, a, b, c_cap)
        excerpt[a] = cells
    return excerpt




def _obedience_toward(paths, actor, protagonist=None):
    """Protagonist->actor obedience stock from pairs state (0 absent)."""
    if protagonist is None:
        protagonist = config_mod.protagonist_id(paths.root)
    pairs_state = _load_pairs_state(paths)
    if isinstance(pairs_state, dict):
        current = pairs_state.get("current") or {}
        row = (current.get(protagonist) or {}).get(str(actor)) or {}
        value = row.get("obedience")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
    return 0


def _fired_entry_rows(current, paths):
    """[(record, entry)] for fired ignition records with entries."""
    seeds = read_json_optional(paths.seeds) or {}
    index = ignition_mod.pool_index(seeds)
    out = []
    for record in ignition_mod.fired_records(current):
        pool = index.get(str(record.get("pool"))) or {}
        entry = ignition_mod.entry_of(pool, record.get("entry")) if record.get("entry") else None
        out.append((record, entry))
    return out


def _resolve_ceiling_map(raw, prefix, maximum, what, current):
    """Normalize a direction ceiling, resolving a bare rung to the
    ignited actor or the sole non-protagonist participant."""
    if raw is None:
        return {}
    ceilings = ss_mod.normalize_ceiling(raw, prefix, maximum, what)
    if "*" in ceilings:
        actor = None
        for record in ignition_mod.fired_records(current):
            if record.get("actor"):
                actor = str(record["actor"])
                break
        if actor is None:
            protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
            others = [
                str(pid) for pid in current.get("participants") or []
                if str(pid) != protagonist
            ]
            if len(others) == 1:
                actor = others[0]
        if actor is None:
            raise EngineError(
                "axes_ceiling_invalid",
                "%s must name its actor; no ignited/sole actor to bind to" % what,
            )
        ceilings[actor] = ceilings.pop("*")
    return ceilings


def _axes_ctx(paths, segment=None, for_verify=False, include_prior_woke=True):
    """Axis S/Z adjudication context for one segment.

    Tables load with the abc pattern (missing = legacy axis,
    malformed = error). Ceilings come from the segment direction;
    the pool landing cap from the fired pool actor's scene
    coordinate next rung; prior_woke_grain from certified beats.
    Verify disables stage gates (obedience may have moved
    since the segment ran; the direction gate already judged it).
    """
    axis_s_table, axis_s_sha = ss_mod.load_axis_s_table(paths.root)
    axis_z_table, axis_z_sha = ss_mod.load_axis_z_table(paths.root)
    abc_table, _abc_sha = abc_mod.load_table(paths.root)
    _cfg = config_mod.load_config(paths.root)
    s_max = ss_mod.axis_s_max(axis_s_table) or 999
    z_max = ss_mod.axis_z_max(axis_z_table) or 999
    segment = segment if isinstance(segment, dict) else {}
    direction = segment.get("direction") if isinstance(segment.get("direction"), dict) else {}
    store = load_progression_store(paths.root)
    protagonist = _protagonist_id(segment) or config_mod.protagonist_id(paths.root)
    obedience = {}
    for pid in segment.get("participants") or []:
        obedience[str(pid)] = _obedience_toward(paths, pid, protagonist)
    if for_verify:
        for _gated in (_cfg.get("stage_gated_actors") or {}):
            obedience[str(_gated)] = 100
    pool_actors = []
    for record in ignition_mod.fired_records(segment):
        if str(record.get("pool")) in (_cfg.get("scene_coordinate_pools") or []):
            pool_actors = ignition_mod.record_actors(record)
            break
    pool_actor = pool_actors[0] if pool_actors else None
    pool_next = None
    pool_next_by_actor = {}
    if pool_actors and abc_table is not None:
        for actor in pool_actors:
            next_map = {}
            for a in ("A2", "A3"):
                coord = ss_mod.pool_coord_for(store, abc_table, actor, a)
                nxt = ss_mod.pool_next_coord(abc_table, coord, a)
                if nxt is None:
                    nxt = {
                        "a": a,
                        "b": abc_mod.max_b(abc_table, a),
                        "c": abc_mod.top_c(abc_table, a, abc_mod.max_b(abc_table, a)),
                    }
                next_map[a] = {"b": nxt["b"], "c": nxt["c"]}
            pool_next_by_actor[actor] = next_map
        pool_next = pool_next_by_actor.get(pool_actor)
    prior_woke = None
    seg_id = segment.get("segment_id")
    if seg_id and include_prior_woke:
        beats = read_json_optional(paths.beats(str(seg_id)))
        if isinstance(beats, list):
            for beat in beats:
                if isinstance(beat, dict) and beat.get("woke_at_beat") is not None:
                    prior_woke = beat["woke_at_beat"]
                    break
    s_ceilings = _resolve_ceiling_map(
        direction.get("s_ceiling"), "S", s_max, "direction.s_ceiling", segment
    ) if direction.get("s_ceiling") is not None else {}
    z_ceilings = _resolve_ceiling_map(
        direction.get("z_ceiling"), "Z", z_max, "direction.z_ceiling", segment
    ) if direction.get("z_ceiling") is not None else {}
    for row in direction.get("actors") or []:
        if not isinstance(row, dict) or not row.get("actor"):
            continue
        for key, prefix, maximum, target in (
            ("s_ceiling", "S", s_max, s_ceilings),
            ("z_ceiling", "Z", z_max, z_ceilings),
        ):
            if row.get(key) is not None:
                target[str(row["actor"])] = ss_mod.parse_rung(
                    row[key], prefix, maximum, "direction.actors.%s" % key
                )
    return {
        "axis_s_table": axis_s_table,
        "axis_s_sha256": axis_s_sha,
        "axis_z_table": axis_z_table,
        "axis_z_sha256": axis_z_sha,
        "abc_table": abc_table,
        "store": store,
        "obedience": obedience,
        "direction_present": bool(direction),
        "s_ceilings": s_ceilings,
        "z_ceilings": z_ceilings,
        "pool_next": pool_next,
        "pool_actor": pool_actor,
        "pool_actors": pool_actors,
        "pool_next_by_actor": pool_next_by_actor,
        "prior_woke_grain": prior_woke,
        "require_a": abc_table is not None,
    }


def _axes_section(paths, current, actor=None):
    """Axis S/Z section sliced per recipient.

    actor=None builds the direction-input section: rung lists are
    sliced to what the fired entry / segment type can reach
    (s_ceiling and z_ceiling both cap at achieved + 1 by gate), a
    user_task segment keeps the whole tables (slice undetermined),
    coordinates stay whole (director layer).

    actor=<id> builds that actor's derivation section: only his
    own s_ceiling / z_ceiling rung slice and his own coordinates;
    with neither ceiling the section is not issued at all.
    """
    ctx = _axes_ctx(paths, current)
    if ctx["axis_s_table"] is None and ctx["axis_z_table"] is None:
        return None
    store = ctx["store"]
    participants = [str(pid) for pid in current.get("participants") or []]
    s_max = ss_mod.axis_s_max(ctx["axis_s_table"]) or 999
    z_max = ss_mod.axis_z_max(ctx["axis_z_table"]) or 999

    def s_rows(cap):
        rows = []
        for row in (ctx["axis_s_table"] or {}).get("rungs") or []:
            if cap is not None and ss_mod.parse_rung(
                row["rung"], "S", s_max, "axis_s.rung"
            ) > cap:
                continue
            rows.append(
                {"rung": row["rung"], "name": row["name"], "tags": row["tags"]}
            )
        return rows

    def z_rows(cap):
        rows = []
        for row in (ctx["axis_z_table"] or {}).get("rungs") or []:
            if cap is not None and ss_mod.parse_rung(
                row["rung"], "Z", z_max, "axis_z.rung"
            ) > cap:
                continue
            rows.append(
                {
                    "rung": row["rung"],
                    "name": row["name"],
                    "wake_probability": row["wake_probability"],
                }
            )
        return rows

    if actor is not None:
        actor = str(actor)
        s_cap = ctx["s_ceilings"].get(actor, ctx["s_ceilings"].get("*"))
        z_cap = ctx["z_ceilings"].get(actor, ctx["z_ceilings"].get("*"))
        if s_cap is None and z_cap is None:
            return None
        section = {
            "axis_s_table_sha256": ctx["axis_s_sha256"],
            "axis_z_table_sha256": ctx["axis_z_sha256"],
        }
        if s_cap is not None:
            section["axis_s_rungs"] = s_rows(s_cap)
        if z_cap is not None:
            section["axis_z_rungs"] = z_rows(z_cap)
        section["axis_s_coordinates"] = {
            actor: (store.get("axis_s_coordinates") or {}).get(actor, "S0")
        }
        section["axis_z_coordinates"] = {
            actor: (store.get("axis_z_coordinates") or {}).get(actor, "Z0")
        }
        section["scene_coordinates"] = {
            scene: {actor: per_actor[actor]}
            for scene, per_actor in (store.get("scene_coordinates") or {}).items()
            if isinstance(per_actor, dict) and actor in per_actor
        }
        if actor in (ctx["pool_actors"] or []):
            section["pool_actor"] = actor
            section["pool_next"] = (ctx["pool_next_by_actor"] or {}).get(
                actor
            )
            section["pool_actors"] = [actor]
            section["pool_next_by_actor"] = {
                actor: (ctx["pool_next_by_actor"] or {}).get(actor)
            }
        return section

    # Direction-input section.
    fired = [
        (record, entry)
        for record, entry in _fired_entry_rows(current, paths)
        if entry is not None
    ]
    section = {
        "axis_s_table_sha256": ctx["axis_s_sha256"],
        "axis_z_table_sha256": ctx["axis_z_sha256"],
    }
    if ignition_mod.task_record(current) is not None and not fired:
        section["axis_s_rungs"] = s_rows(None)
        section["axis_z_rungs"] = z_rows(None)
    elif fired:
        applicable_a = set()
        sleep_entry = False
        z_floor = 0
        for _record, entry in fired:
            applicable_a.update((entry.get("abc") or {}).get("a") or [])
            if ignition_mod.entry_is_sleep(entry):
                sleep_entry = True
                raw_min = (entry.get("sleep") or {}).get("z_min")
                if raw_min is not None:
                    z_floor = max(
                        z_floor,
                        ss_mod.parse_rung(
                            raw_min, "Z", z_max, "sleep.z_min"
                        ),
                    )
        if applicable_a & {"A1", "A2"} and not sleep_entry:
            s_cap = max(
                [
                    ss_mod.achieved_index(
                        store.get("axis_s_coordinates"), pid, "S", s_max
                    )
                    + 1
                    for pid in participants
                ]
                or [1]
            )
            section["axis_s_rungs"] = s_rows(min(s_cap, s_max))
        if sleep_entry:
            z_cap = max(
                [
                    ss_mod.achieved_index(
                        store.get("axis_z_coordinates"), pid, "Z", z_max
                    )
                    + 1
                    for pid in participants
                ]
                or [1]
            )
            section["axis_z_rungs"] = z_rows(
                min(max(z_cap, z_floor), z_max)
            )
    section["axis_s_coordinates"] = {
        pid: (store.get("axis_s_coordinates") or {}).get(pid, "S0")
        for pid in participants
    }
    section["axis_z_coordinates"] = {
        pid: (store.get("axis_z_coordinates") or {}).get(pid, "Z0")
        for pid in participants
    }
    section["scene_coordinates"] = store.get("scene_coordinates") or {}
    if ctx["pool_actor"]:
        section["pool_actor"] = ctx["pool_actor"]
        section["pool_next"] = ctx["pool_next"]
        section["pool_actors"] = ctx["pool_actors"]
        section["pool_next_by_actor"] = ctx["pool_next_by_actor"]
    return section


def _axes_direction_section(paths, current):
    return _axes_section(paths, current)


def _direction_actor_columns(direction, actor):
    """Escalated abc_columns of one direction.actors row ({} absent)."""
    for row in (direction or {}).get("actors") or []:
        if isinstance(row, dict) and str(row.get("actor")) == str(actor):
            columns = row.get("abc_columns")
            if isinstance(columns, dict):
                return {
                    str(a): col for a, col in columns.items()
                    if isinstance(col, dict)
                    and isinstance(col.get("b_ceiling"), int)
                    and col["b_ceiling"] > 0
                }
            return {}
    return {}


def _enforce_axes_direction_gate(current, paths, payload):
    """Direction gate: S/Z ceilings, dormant-entry z_ceiling,
    scene-coordinate pool cap, capped-pool ceiling, entry applicable-A.
    """
    direction = payload.get("direction") or {}
    participants = [str(pid) for pid in current.get("participants") or []]
    protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    ctx = _axes_ctx(paths, current)
    store = ctx["store"]
    columns = direction.get("abc_columns") if isinstance(direction.get("abc_columns"), dict) else {}
    escalated_columns = {
        str(a): col for a, col in columns.items()
        if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int) and col["b_ceiling"] > 0
    }
    records = ignition_mod.ignition_records(current)
    fired_rows = _fired_entry_rows(current, paths)
    # Ceilings may sit on direction.actors rows (v1.91); the ctx
    # builder merges both surfaces. The payload direction is not
    # stored yet, so judge against a merged view.
    merged = dict(current)
    merged["direction"] = direction
    gate_ctx = _axes_ctx(paths, merged)
    s_ceilings = gate_ctx["s_ceilings"]
    z_ceilings = gate_ctx["z_ceilings"]
    if (
        records
        and not fired_rows
        and ignition_mod.task_record(current) is None
        and (s_ceilings or z_ceilings)
    ):
        raise EngineError(
            "ignition_not_fired",
            "segment %s did not ignite; s/z ceilings are escalated direction"
            % current.get("segment_id"),
        )
    for actor, ceiling in sorted(s_ceilings.items()):
        if actor == "*":
            continue
        if ctx["axis_s_table"] is None:
            raise EngineError(
                "axis_s_table_invalid",
                "direction carries s_ceiling but the dataset has no axis_s.json",
            )
        if actor not in participants:
            raise EngineError(
                "axes_ceiling_invalid",
                "s_ceiling actor %s is not a segment participant" % actor,
            )
        achieved = ss_mod.achieved_index(
            store.get("axis_s_coordinates"), actor, "S", ss_mod.axis_s_max(ctx["axis_s_table"]) or 999
        )
        ss_mod.check_s_ceiling(
            ctx["axis_s_table"], actor, ceiling, achieved,
            _obedience_toward(paths, actor, protagonist), columns,
        )
    for actor, ceiling in sorted(z_ceilings.items()):
        if actor == "*":
            continue
        if ctx["axis_z_table"] is None:
            raise EngineError(
                "axis_z_table_invalid",
                "direction carries z_ceiling but the dataset has no axis_z.json",
            )
        if actor not in participants:
            raise EngineError(
                "axes_ceiling_invalid",
                "z_ceiling actor %s is not a segment participant" % actor,
            )
        achieved = ss_mod.achieved_index(
            store.get("axis_z_coordinates"), actor, "Z", ss_mod.axis_z_max(ctx["axis_z_table"]) or 999
        )
        ss_mod.check_z_ceiling(actor, ceiling, achieved)
    for record, entry in fired_rows:
        pool_id = str(record.get("pool"))
        actor = str(record["actor"]) if record.get("actor") else None
        if entry is not None:
            applicable = (entry.get("abc") or {}).get("a")
            if isinstance(applicable, list) and applicable:
                for a in sorted(escalated_columns):
                    if a not in applicable:
                        raise EngineError(
                            "ignition_a_not_applicable",
                            "abc_columns.%s is outside ignited entry %s/%s "
                            "applicable A %s" % (a, pool_id, entry.get("id"), applicable),
                        )
        if entry is not None and ignition_mod.entry_is_sleep(entry):
            if ctx["axis_z_table"] is None:
                raise EngineError(
                    "axis_z_table_invalid",
                    "ignited dormant entry %s but the dataset has no axis_z.json"
                    % entry.get("id"),
                )
            z_min = None
            raw_min = (entry.get("sleep") or {}).get("z_min")
            if raw_min is not None:
                z_min = ss_mod.parse_rung(raw_min, "Z", ss_mod.axis_z_max(ctx["axis_z_table"]) or 999, "dormant.z_min")
            if actor is not None:
                if actor not in z_ceilings:
                    raise EngineError(
                        "dormant_ceiling_missing",
                        "dormant segment %s direction must carry z_ceiling "
                        "for ignited actor %s" % (current.get("segment_id"), actor),
                    )
                achieved = ss_mod.achieved_index(
                    store.get("axis_z_coordinates"), actor, "Z", ss_mod.axis_z_max(ctx["axis_z_table"]) or 999
                )
                ss_mod.check_z_ceiling(actor, z_ceilings[actor], achieved, z_min)
        if pool_id in (config_mod.load_config(paths.root).get("scene_coordinate_pools") or []):
            # v1.91: every diced pool actor caps at the actor's own
            # pool coordinate next rung; cast presence no longer
            # filters eligibility.
            for pool_actor in ignition_mod.record_actors(record):
                if ctx["abc_table"] is None:
                    continue
                actor_columns = _direction_actor_columns(direction, pool_actor)
                check_columns = actor_columns if actor_columns else escalated_columns
                for a, col in sorted(check_columns.items()):
                    coord = ss_mod.pool_coord_for(
                        store, ctx["abc_table"], pool_actor, a
                    )
                    nxt = ss_mod.pool_next_coord(ctx["abc_table"], coord, a)
                    ceiling_coord = (
                        {"b": nxt["b"], "c": nxt["c"]} if nxt else coord
                    )
                    if ss_mod.coord_exceeds(
                        {"b": col["b_ceiling"], "c": col.get("c_target") or 0},
                        ceiling_coord,
                    ):
                        raise EngineError(
                            "pool_ceiling_exceeded",
                            "abc_columns.%s ceiling B%s-C%s exceeds %s "
                            "pool coordinate %s next rung %s"
                            % (a, col["b_ceiling"], col.get("c_target"), pool_actor, coord, ceiling_coord),
                        )
        _capped = (config_mod.load_config(paths.root).get("capped_pools") or {}).get(pool_id)
        if _capped is not None:
            meeting_columns = dict(escalated_columns)
            for row in direction.get("actors") or []:
                if isinstance(row, dict):
                    meeting_columns.update(
                        _direction_actor_columns(direction, str(row.get("actor")))
                    )
            for a, col in sorted(meeting_columns.items()):
                if col["b_ceiling"] > int(_capped):
                    raise EngineError(
                        "pool_cap_exceeded",
                        "abc_columns.%s b_ceiling %s exceeds the pool "
                        "cap B%s" % (a, col["b_ceiling"], _capped),
                    )


TASK_TARGET_KINDS = ("coordinate", "behavior_class", "open")


def _validate_task_record(paths, segment):
    """Validate basis.task / basis.candidate_seats at open (v1.91).

    task: {task_id, source_ref, actors[] (may be empty = dice at
    screen), scene, target{kind, a?, b?, c?, class?}, deadline?}.
    At most 4 named actors; overflow refuses registration.
    candidate_seats: pre-listed candidate ids for empty-row pools.
    """
    basis = segment.get("basis") if isinstance(segment.get("basis"), dict) else {}
    participants = [str(pid) for pid in segment.get("participants") or []]
    seats = basis.get("candidate_seats")
    if seats is not None:
        if not isinstance(seats, list) or any(
            not isinstance(s, str) or not s.strip() for s in seats
        ):
            raise EngineError(
                "invalid_segment",
                "basis.candidate_seats must be a list of character ids",
            )
        for seat in seats:
            if seat not in participants:
                raise EngineError(
                    "invalid_segment",
                    "candidate seat %s is not a segment participant" % seat,
                )
            if not paths.character(seat).is_file():
                raise EngineError(
                    "missing_character_file",
                    "candidate seat %s has no character file" % seat,
                )
    task = basis.get("task")
    if task is None:
        return None
    require_object(task, "basis.task", code="invalid_task")
    for field in ("task_id", "source_ref"):
        value = task.get(field)
        if not isinstance(value, str) or not value.strip():
            raise EngineError(
                "invalid_task", "basis.task.%s must be a non-empty string" % field
            )
    actors = task.get("actors") or []
    if not isinstance(actors, list) or any(
        not isinstance(a, str) or not a.strip() for a in actors
    ):
        raise EngineError(
            "invalid_task", "basis.task.actors must be a list of character ids"
        )
    if len(actors) > ignition_mod.MAX_ACTORS:
        raise EngineError(
            "task_actor_overflow",
            "user_task %s names %s actors; at most %s may act — "
            "registration refused, report to the user"
            % (task["task_id"], len(actors), ignition_mod.MAX_ACTORS),
        )
    if len(set(actors)) != len(actors):
        raise EngineError("invalid_task", "basis.task.actors duplicates an actor")
    for actor in actors:
        if actor not in participants:
            raise EngineError(
                "invalid_task",
                "task actor %s is not a segment participant" % actor,
            )
        if not paths.character(actor).is_file():
            raise EngineError(
                "missing_character_file",
                "task actor %s has no character file" % actor,
            )
    target = task.get("target")
    require_object(target, "basis.task.target", code="invalid_task")
    kind = target.get("kind")
    if kind not in TASK_TARGET_KINDS:
        raise EngineError(
            "invalid_task",
            "basis.task.target.kind must be one of %s"
            % ", ".join(TASK_TARGET_KINDS),
        )
    if kind == "coordinate":
        table, _sha = abc_mod.load_table(paths.root)
        if table is not None:
            abc_mod.validate_coordinate(table, target, "basis.task.target")
        elif target.get("a") not in ("A1", "A2", "A3"):
            raise EngineError(
                "invalid_task", "basis.task.target.a must be A1/A2/A3"
            )
    if kind == "behavior_class":
        if not isinstance(target.get("class"), str) or not target["class"].strip():
            raise EngineError(
                "invalid_task",
                "basis.task.target.class must name the behavior class",
            )
    deadline = task.get("deadline")
    if deadline is not None and parse_iso8601(deadline) is None:
        raise EngineError(
            "invalid_task", "basis.task.deadline must be ISO-8601"
        )
    return task


def run_segment_open(datadir, segment_path):
    paths = Paths(datadir)
    _require_datadir(paths)
    require_timeline_advancing(paths)
    if paths.segment_current.exists():
        raise EngineError("segment_already_open", "a segment is already open")

    segment = read_json(segment_path)
    require_object(segment, "segment", code="invalid_segment")
    require_keys(segment, ("segment_id", "participants"), "segment", code="invalid_segment")
    # Pipeline products never enter through the open door: steps
    # are installed by segment script, direction and grains by
    # segment set-direction, each through its own gates. A
    # segment file that carries any of them is refused outright.
    for _field in ("steps", "direction", "grains"):
        if segment.get(_field):
            raise EngineError(
                "pipeline_bypass",
                "segment file carries %s; %s is produced by the "
                "pipeline, not supplied at open" % (_field, _field),
            )
    # v1.88: basis.ignition is stamped by seed screen from the
    # program dice; a shell carrying one is forging the judgment.
    _shell_basis = segment.get("basis")
    if isinstance(_shell_basis, dict) and "axes" in _shell_basis:
        raise EngineError(
            "pipeline_bypass",
            "segment file carries basis.axes; the axis table "
            "stamp is produced at open, not supplied in the shell",
        )
    if isinstance(_shell_basis, dict) and (
        "absent_candidates" in _shell_basis
        or "absence_notice" in _shell_basis
    ):
        raise EngineError(
            "pipeline_bypass",
            "segment file carries basis.absent_candidates/"
            "absence_notice; absence is stamped by seed screen "
            "(v1.98), not supplied at open",
        )
    if isinstance(_shell_basis, dict) and (
        "absent_candidates" in _shell_basis
        or "absence_notice" in _shell_basis
    ):
        raise EngineError(
            "pipeline_bypass",
            "segment file carries basis.absent_candidates/"
            "absence_notice; absence is stamped by seed screen "
            "(v1.98), not supplied at open",
        )
    if isinstance(_shell_basis, dict) and "ignition" in _shell_basis:
        raise EngineError(
            "pipeline_bypass",
            "segment file carries basis.ignition; ignition is produced "
            "by seed screen, not supplied at open",
        )
    if isinstance(_shell_basis, dict) and "contest_version" in _shell_basis:
        raise EngineError(
            "pipeline_bypass",
            "segment file carries basis.contest_version; the contest "
            "regime stamp is produced at open, not supplied in the shell",
        )
    for field in SEGMENT_FIELDS:
        segment.setdefault(field, _segment_default(field))

    seg_id = nonempty_text(segment["segment_id"], "segment_id", code="invalid_segment")
    participants = require_list(segment["participants"], "participants", code="invalid_segment")
    if not participants:
        raise EngineError("invalid_segment", "participants is empty")
    for pid in participants:
        nonempty_text(pid, "participant id", code="invalid_segment")

    # Direction and grains start empty (the bypass check above
    # guarantees it) and are written after seed screening via
    # run_segment_set_direction (Q20 before Q16).

    _validate_task_record(paths, segment)
    # v1.98: a declared stand-in (basis.substitute) must be a light
    # presence filling a structural role, never a candidate himself.
    presence_mod.validate_substitute(
        paths, segment, read_json_optional(paths.seeds) or {}
    )
    missing = []
    for pid in participants:
        if not paths.character(pid).is_file():
            missing.append(str(pid))
    if missing:
        raise EngineError(
            "missing_character_file",
            "missing character file(s): %s" % ", ".join(missing),
        )

    day = read_json(paths.day)
    day_seg = _find_day_segment(day, seg_id)
    if day_seg is None:
        raise EngineError("segment_not_pending", "no day.json segment with id %s" % seg_id)
    if day_seg["status"] == "elapsed":
        raise EngineError("segment_not_pending", "segment %s is elapsed" % seg_id)
    if day_seg["status"] not in ("pending", "current"):
        raise EngineError("segment_not_pending", "segment %s is not pending" % seg_id)
    require_prior_replan(paths, day, seg_id)
    _enforce_day_refresh_gate(paths, day, seg_id)

    characters = {}
    for pid in participants:
        characters[pid] = attach_memory_view(
            paths, pid, read_json(paths.character(pid))
        )

    current = copy.deepcopy(segment)
    current["status"] = "current"
    current["segment_id"] = seg_id
    if not isinstance(current.get("seed_screening"), dict):
        current["seed_screening"] = {}
    if not isinstance(current.get("basis"), dict):
        current["basis"] = {}

    # v1.87 ABC stamp: table version hash + segment-start insider
    # registry frozen into basis.abc. Datasets without abc.json open
    # exactly as before.
    _abc_table, _abc_sha = abc_mod.load_table(paths.root)
    if _abc_table is not None:
        light_range = current["basis"].get("abc_light_range")
        if light_range is not None:
            if (
                not isinstance(light_range, list)
                or len(light_range) != 2
                or not all(
                    isinstance(v, int) and not isinstance(v, bool)
                    for v in light_range
                )
                or light_range[0] > light_range[1]
            ):
                raise EngineError(
                    "abc_presence_invalid",
                    "basis.abc_light_range must be [min, max] integers",
                )
        current["basis"]["abc"] = {
            "version": _abc_table.get("version"),
            "table_sha256": _abc_sha,
            "insiders_at_open": abc_mod.load_insiders(paths.root),
            "light_range": light_range,
        }

    # v1.99 contest/paving stamp: segments opened from now on run
    # the contest probability + C-paving state machine; stock
    # segments (no stamp) keep the legacy descent form.
    current["basis"]["contest_version"] = "1.99"
    current["basis"]["param_version"] = "2.1"  # v2.1 param/channel regime

    # Axis stamp: table hashes frozen into basis.axes
    # so verify can flag a table changed under a graded segment.
    _axis_s_table, _axis_s_sha = ss_mod.load_axis_s_table(paths.root)
    _axis_z_table, _axis_z_sha = ss_mod.load_axis_z_table(paths.root)
    if _axis_s_table is not None or _axis_z_table is not None:
        current["basis"]["axes"] = {
            "axis_s_version": (_axis_s_table or {}).get("version"),
            "axis_s_table_sha256": _axis_s_sha,
            "axis_z_version": (_axis_z_table or {}).get("version"),
            "axis_z_table_sha256": _axis_z_sha,
        }

    world = read_json(paths.world)
    # v1.97 clothing: freeze segment-start layers + weather into
    # basis so close reconciliation reads the open-time state.
    _clothing_start = {}
    for _pid in participants:
        _layers = _clothing_world_layers(world, str(_pid))
        if _layers is not None:
            _clothing_start[str(_pid)] = copy.deepcopy(_layers)
    if _clothing_start:
        current["basis"]["clothing_start"] = _clothing_start
        _weather_doc = clothing_mod.load_weather(paths.root) or {}
        if _weather_doc.get("current"):
            current["basis"]["weather"] = copy.deepcopy(_weather_doc["current"])
    beh_doc, beh_completed = prepare_clock(paths, world.get("world_time"))
    if beh_doc is not None:
        current["basis"]["behavior_constraints"] = constraint_rows(beh_doc, current)
    world["current_segment_id"] = seg_id

    for seg in day["segments"]:
        if seg.get("id") == seg_id:
            seg["status"] = "current"
    day["version"] = int(day.get("version") or 0) + 1

    work_basis = {}
    if isinstance(current.get("basis"), dict):
        work_basis.update(copy.deepcopy(current["basis"]))
    work_basis["direction"] = copy.deepcopy(current["direction"])
    work_basis["state_audit"] = copy.deepcopy(current.get("state_audit") or {})
    work_basis["seed_screening"] = copy.deepcopy(current.get("seed_screening") or {})
    work_basis.setdefault("rolls", [])

    _guard_basis(current.get("basis"), work_basis, segment=current)
    personal_writes, pairs_write, threats_write, settled = _prepare_open_settlement(
        paths, world, day, current, [str(pid) for pid in participants]
    )
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    tx.write_json("world.json", world)
    tx.write_json("day.json", day)
    tx.write_json(relpath("work", seg_id, "basis.json"), work_basis)
    tx.write_json(
        relpath("work", seg_id, "pipeline.json"), _new_pipeline_record(seg_id)
    )
    tx.mkdir(relpath("work", seg_id, "packages"))
    for pid in participants:
        compartment = _seed_compartment(characters[pid])
        tx.write_json(relpath("work", seg_id, "compartments", "%s.json" % pid), compartment)
    _stage_settlement(tx, personal_writes, pairs_write, threats_write)
    if beh_completed:
        tx.write_json("behaviors.json", beh_doc)
    hashes = tx.commit()
    opened = {
        "segment_id": seg_id,
        "participants": list(participants),
        "settled": settled,
    }
    if beh_doc is not None:
        opened["behaviors_completed"] = beh_completed
    return opened, hashes, None


def _require_direction_set(current):
    if not current.get("direction") or not current.get("grains"):
        raise EngineError(
            "direction_not_set",
            "segment %s has no direction/grains yet; set them with "
            "segment set-direction after seed screening"
            % current.get("segment_id"),
        )



SEGMENT_CLASSES = ("solo", "multi_daily", "multi_escalated")


def _effective_segment_class(paths, current, record=None):
    """The segment's V22 class. The pipeline record's declaration
    wins; a record without one (pre-V22) falls back to the only
    behaviour that existed then: solo for one participant,
    multi_escalated for several."""
    if record is None:
        record = _load_pipeline_record(paths, str(current.get("segment_id")))
    if record is not None and record.get("segment_class") in SEGMENT_CLASSES:
        return record["segment_class"]
    participants = current.get("participants") or []
    return "solo" if len(participants) <= 1 else "multi_escalated"


def _fired_seed_candidates(current):
    """(pool_id, entry_id, record) for every fired seed of the segment.

    Two record shapes name the fired entry: the legacy seed_screening
    row (pool_id + selected, stamped by seed select) and the v1.88+
    ignition record in basis.ignition (pool + entry, stamped by seed
    screen; fired_records also synthesizes the Passby pass-by hit as a
    pass-by record of the same shape). Reading only the legacy shape
    left every consumer of the fired entry disarmed whenever seed
    select was skipped — tendency_refs never auto-merged and the
    intimacy/class gates never saw the entry (D26-T2). Legacy rows
    come first so a confirmed select keeps its executor_ids; the
    same (pool_id, entry_id) from both shapes counts once. Unfired
    records name no entry and are skipped.
    """
    out = []
    seen = set()
    for pools in _segment_pool_lists(current):
        for rec in pools:
            seed_id = _fired_selected_seed_id(rec)
            if seed_id is None:
                continue
            key = (str(rec.get("pool_id")), seed_id)
            if key in seen:
                continue
            seen.add(key)
            out.append((key[0], seed_id, rec))
    for rec in ignition_mod.fired_records(current):
        entry = rec.get("entry")
        if not isinstance(entry, str) or not entry.strip():
            continue
        key = (str(rec.get("pool")), entry.strip())
        if key in seen:
            continue
        seen.add(key)
        out.append((key[0], key[1], rec))
    return out


def _selected_seed_entries(current, paths):
    """(pool_id, entry) for every fired seed of the segment."""
    seeds = read_json_optional(paths.seeds) or {}
    pool_index = {
        str(p.get("pool_id")): p
        for p in seeds.get("pools") or []
        if isinstance(p, dict)
    }
    out = []
    for pool_id, seed_id, _rec in _fired_seed_candidates(current):
        pool = pool_index.get(pool_id) or {}
        for item in pool.get("entries") or []:
            if isinstance(item, dict) and str(item.get("id")) == seed_id:
                out.append((pool_id, item))
                break
    return out


def _intimacy_established_pairs(paths, protagonist=None):
    """Established layer = achieved ABC coordinate (any A, b>=1)
    or insiders registry."""
    if protagonist is None:
        protagonist = config_mod.protagonist_id(paths.root)
    pairs = set()
    store = load_progression_store(paths.root)
    for actor, per_a in (store.get("coordinates") or {}).items():
        if any(isinstance(c, dict) and int(c.get("b") or 0) >= 1
               for c in (per_a or {}).values()):
            pairs.add(tuple(sorted((protagonist, str(actor)))))
    try:
        for actor in abc_mod.load_insiders(paths.root):
            pairs.add(tuple(sorted((protagonist, str(actor)))))
    except Exception:
        pass
    return pairs


def _seed_intimacy_gate_error(entry, established, protagonist):
    named = str(entry.get("named_person") or "")
    if tuple(sorted((protagonist, named))) in established:
        return None
    return EngineError(
        "seed_intimacy_gate",
        "seed %s names %s, who shares no established intimacy "
        "layer with %s yet" % (entry.get("id"), named, protagonist),
    )


def _enforce_seed_intimacy_gate(current, paths):
    """Named seeds with requires_intimacy select only for a person
    who already shares a first layer of intimacy with the protagonist."""
    established = None
    protagonist = None
    for _pool_id, entry in _selected_seed_entries(current, paths):
        if entry.get("requires_intimacy") is not True:
            continue
        if established is None:
            protagonist = _protagonist_id(current)
            established = _intimacy_established_pairs(paths, protagonist)
        err = _seed_intimacy_gate_error(entry, established, protagonist)
        if err is not None:
            raise err


CLASS_DRIVERS = ("ignition", "user_task")


def _validate_segment_class_declaration(current, paths, payload):
    """Segment class + driver enum (V22, tightened v1.91).

    Solo is derived from the roster. A multi roster declares
    multi_daily or multi_escalated. multi_escalated must be driven by a
    fired ignition record (class_driver="ignition") or a user_task
    record in basis.task (class_driver="user_task"); with neither,
    the declaration is refused `multi_escalated_undriven` — free-text
    drivers no longer open the escalated channel. A legacy free-text
    driver on a segment that does carry a source is normalized to
    the canonical enum (transition compatibility for the running
    patrol; stored records are never rewritten). A selected escalated
    seed forces multi_escalated. Returns (segment_class, class_driver).
    """
    participants = [str(p) for p in current.get("participants") or []]
    declared = payload.get("segment_class")
    driver = payload.get("class_driver")
    if len(participants) < 2:
        if declared not in (None, "solo"):
            raise EngineError(
                "invalid_segment_class",
                "segment %s has one participant; its class is solo"
                % current.get("segment_id"),
            )
        return "solo", None
    if declared not in ("multi_daily", "multi_escalated"):
        raise EngineError(
            "invalid_segment_class",
            "multi-participant segment %s must declare segment_class "
            "multi_daily or multi_escalated" % current.get("segment_id"),
        )
    fired = bool(ignition_mod.fired_records(current))
    task = ignition_mod.task_record(current)
    canonical = None
    if declared == "multi_escalated":
        if fired and task is not None:
            canonical = driver if driver in CLASS_DRIVERS else "ignition"
        elif fired:
            canonical = "ignition"
        elif task is not None:
            canonical = "user_task"
        else:
            raise EngineError(
                "multi_escalated_undriven",
                "multi_escalated segment %s has neither a fired ignition "
                "record nor a basis.task user_task record; free-text "
                "class_driver no longer opens the escalated channel"
                % current.get("segment_id"),
            )
        if driver in CLASS_DRIVERS and driver != canonical and not (fired and task):
            raise EngineError(
                "class_driver_invalid",
                "class_driver %s contradicts the segment's escalated "
                "source (%s)" % (driver, canonical),
            )
    for _pool_id, entry in _selected_seed_entries(current, paths):
        if entry.get("escalated") is True and declared != "multi_escalated":
            raise EngineError(
                "segment_class_mismatch",
                "selected seed %s is escalated; segment class must be "
                "multi_escalated" % entry.get("id"),
            )
    return declared, canonical


def _validate_tendency_options(current, paths, payload, seg_class):
    """V23 tendency options, declared with the direction file.

    The director picks at most three entries from the seed library's
    tendencies section, each citing a personality line and a scene fact;
    only a multi_escalated segment may carry picked options. Entries an
    ignited seed tags via tendency_refs join the stored set automatically
    (marked via_seed), so a fired seed's tendency is always a candidate.
    Returns the stored option list.
    """
    raw = payload.get("tendency_options")
    picked = []
    if raw is not None:
        require_list(
            raw, "direction file tendency_options", code="invalid_direction"
        )
        library = (
            tendency_entries(read_json(paths.seeds)) if paths.seeds.is_file() else {}
        )
        seen = set()
        for i, item in enumerate(raw):
            what = "tendency_options[%s]" % i
            require_object(item, what, code="invalid_direction")
            require_keys(
                item,
                ("entry_id", "cited_personality", "cited_facts"),
                what,
                code="invalid_direction",
            )
            entry_id = item["entry_id"]
            if entry_id not in library:
                raise EngineError(
                    "tendency_option_unknown",
                    "%s names tendency %s, which is not in the seed library"
                    % (what, entry_id),
                )
            for field in ("cited_personality", "cited_facts"):
                value = item[field]
                if not isinstance(value, str) or not value.strip():
                    raise EngineError(
                        "invalid_direction", "%s.%s is empty" % (what, field)
                    )
            if entry_id in seen:
                raise EngineError(
                    "invalid_direction",
                    "%s duplicates tendency %s" % (what, entry_id),
                )
            seen.add(entry_id)
            picked.append(
                {
                    "entry_id": entry_id,
                    "cited_personality": item["cited_personality"],
                    "cited_facts": item["cited_facts"],
                }
            )
        if len(picked) > 3:
            raise EngineError(
                "tendency_option_overflow",
                "direction file declares %s tendency options; at most 3"
                % len(picked),
            )
    if picked and seg_class != "multi_escalated":
        raise EngineError(
            "tendency_class_mismatch",
            "tendency options apply only to multi_escalated segments; "
            "segment %s is %s" % (current.get("segment_id"), seg_class),
        )
    have = {item["entry_id"] for item in picked}
    if seg_class == "multi_escalated":
        for _pool_id, entry in _selected_seed_entries(current, paths):
            for ref in entry.get("tendency_refs") or []:
                if ref not in have:
                    picked.append({"entry_id": ref, "via_seed": entry.get("id")})
                    have.add(ref)
    return picked


def _enforce_ignition_direction_gate(current, paths, seg_class, payload):
    """Ignition hard gate at set-direction (v1.88, v1.91 per-actor).

    Armed when basis.ignition records exist. None fired and no
    user_task: no multi_escalated, no escalated columns/targets. Fired:
    multi_daily refused; direction.actors ceilings sit inside each
    actor's own row b_range (legacy shared abc_columns inside the
    entry union range). A user_task segment runs escalated on the task
    record even when its pool did not ignite.
    """
    records = ignition_mod.ignition_records(current)
    if not records:
        return
    direction = payload.get("direction") or {}
    columns = direction.get("abc_columns")
    escalated_columns = {}
    if isinstance(columns, dict):
        for a, col in columns.items():
            if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int):
                if col["b_ceiling"] > 0:
                    escalated_columns[str(a)] = col["b_ceiling"]
    fired = [row for row in records if row.get("fired") is True]
    task = ignition_mod.task_record(current)
    if not fired and task is None:
        if seg_class == "multi_escalated":
            raise EngineError(
                "ignition_not_fired",
                "segment %s did not ignite (%s); it is a daily segment "
                "and cannot declare multi_escalated"
                % (
                    current.get("segment_id"),
                    ", ".join(
                        "%s roll %.4f >= p %.4f"
                        % (row.get("pool"), row.get("roll") or 0, row.get("p") or 0)
                        for row in records
                    ),
                ),
            )
        if escalated_columns:
            raise EngineError(
                "ignition_not_fired",
                "segment %s did not ignite; escalated abc_columns %s are "
                "refused" % (current.get("segment_id"), escalated_columns),
            )
        for grain in payload.get("grains") or []:
            target = grain.get("abc_target") if isinstance(grain, dict) else None
            if isinstance(target, dict) and int(target.get("b") or 0) > 0:
                raise EngineError(
                    "ignition_not_fired",
                    "segment %s did not ignite; grain abc_target %s is "
                    "escalated" % (current.get("segment_id"), target),
                )
        return
    if fired and seg_class == "multi_daily":
        raise EngineError(
            "segment_class_mismatch",
            "segment %s ignited (%s); segment class must be multi_escalated"
            % (
                current.get("segment_id"),
                ", ".join(str(row.get("pool")) for row in fired),
            ),
        )
    seeds = read_json_optional(paths.seeds) or {}
    actor_rows = ignition_mod.fired_actor_rows(current, seeds)
    direction_actors = direction.get("actors")
    if isinstance(direction_actors, list) and direction_actors:
        for row in direction_actors:
            if not isinstance(row, dict):
                continue
            actor = str(row.get("actor"))
            found = actor_rows.get(actor)
            if found is None:
                continue
            pool_id, entry_id, seed_row = found
            rng = ignition_mod.row_b_range(seed_row)
            if rng is None:
                continue
            for a, col in sorted(_direction_actor_columns(direction, actor).items()):
                ceiling = col["b_ceiling"]
                if not rng[0] <= ceiling <= rng[1]:
                    raise EngineError(
                        "ignition_b_range_exceeded",
                        "direction.actors %s abc_columns.%s b_ceiling %s "
                        "outside ignited row %s/%s b_range [%s, %s]"
                        % (actor, a, ceiling, pool_id, entry_id, rng[0], rng[1]),
                    )
    # Shared abc_columns are checked even when per-actor rows exist
    # (synthesized rows cap at the row range and must not mask a
    # filed shared ceiling outside the entry range).
    for pool_id, entry_id, (lo, hi) in ignition_mod.fired_entry_ranges(
        current, seeds
    ):
        for a, ceiling in sorted(escalated_columns.items()):
            if not lo <= ceiling <= hi:
                raise EngineError(
                    "ignition_b_range_exceeded",
                    "abc_columns.%s b_ceiling %s outside ignited entry "
                    "%s/%s b_range [%s, %s]"
                    % (a, ceiling, pool_id, entry_id, lo, hi),
                )



def _enforce_invite_seat_for_b8(current, direction, escalated_actors):
    """A2 ceiling reaching B8 needs an invitable seat (v1.91).

    B8 is the invitation cell: without a light presence or an
    undiced filed participant on scene there is nobody to invite,
    so the ceiling may not reach B8.
    """
    ceilings = []
    shared = direction.get("abc_columns")
    if isinstance(shared, dict):
        col = shared.get("A2")
        if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int):
            ceilings.append(col["b_ceiling"])
    for row in direction.get("actors") or []:
        if not isinstance(row, dict):
            continue
        col = (row.get("abc_columns") or {}).get("A2")
        if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int):
            ceilings.append(col["b_ceiling"])
    if not ceilings or max(ceilings) < 8:
        return
    basis = current.get("basis") if isinstance(current.get("basis"), dict) else {}
    light_range = basis.get("abc_light_range")
    has_light = (
        isinstance(light_range, list) and len(light_range) == 2
        and isinstance(light_range[1], int) and light_range[1] > 0
    )
    participants = [str(p) for p in current.get("participants") or []]
    # v1.98: an undiced encounter-pool candidate is absent and
    # cannot be the invitable seat; only light presences (and, in
    # structural pools, present undiced participants) can.
    absent = set(presence_mod.absent_candidates(current) or [])
    undiced = [
        p for p in participants[1:]
        if p not in (escalated_actors or []) and p not in absent
    ]
    if not has_light and not undiced:
        raise EngineError(
            "invite_seat_missing",
            "direction A2 ceiling reaches B8 (invitation cell) but "
            "the scene has no invitable seat: no light presence "
            "(basis.abc_light_range) and no undiced filed participant",
        )


def _validate_direction_actors(current, paths, payload, seg_class):
    """direction.actors per-actor ceilings (v1.91).

    Each row names a diced/task actor with the actor's own abc_columns
    (validated against the table) and optional s/z ceilings.
    When a multi-actor segment's direction carries no actors rows,
    the engine synthesizes them from the shared abc_columns capped
    at each actor's row range, so a direction filed in the legacy
    shape still lands per-actor ceilings on disk.
    """
    direction = payload.get("direction") or {}
    escalated_actors = ignition_mod.escalated_actor_set(current)
    for actor in ignition_mod.task_actors(current):
        if actor not in escalated_actors:
            escalated_actors.append(actor)
    rows = direction.get("actors")
    table = None
    ctx = _abc_ctx(paths, current)
    if ctx is not None:
        table = ctx["table"]
    if rows is not None:
        if not isinstance(rows, list) or not rows:
            raise EngineError(
                "abc_direction_invalid",
                "direction.actors must be a non-empty list",
            )
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or not row.get("actor"):
                raise EngineError(
                    "abc_direction_invalid",
                    "direction.actors rows must name an actor",
                )
            actor = str(row["actor"])
            if actor in seen:
                raise EngineError(
                    "abc_direction_invalid",
                    "direction.actors duplicates %s" % actor,
                )
            seen.add(actor)
            presence_mod.enforce_not_absent(
                current, actor, "direction.actors"
            )
            if escalated_actors and actor not in escalated_actors:
                raise EngineError(
                    "abc_actor_not_diced",
                    "direction.actors %s is not in the diced/task "
                    "actor set %s" % (actor, escalated_actors),
                )
            if isinstance(row.get("abc_columns"), dict) and table is not None:
                abc_mod.validate_direction_columns(
                    table, {"abc_columns": row["abc_columns"]}, []
                )
        _enforce_invite_seat_for_b8(current, direction, escalated_actors)
        return rows
    if seg_class != "multi_escalated" or not escalated_actors:
        return None
    shared = direction.get("abc_columns")
    if not isinstance(shared, dict) or table is None:
        return None
    seeds = read_json_optional(paths.seeds) or {}
    actor_rows = ignition_mod.fired_actor_rows(current, seeds)
    task = ignition_mod.task_record(current)
    synthesized = []
    for actor in escalated_actors:
        found = actor_rows.get(actor)
        rng = ignition_mod.row_b_range(found[2]) if found else None
        applicable = None
        if found is not None:
            applicable = found[2].get("a")
        cols = {}
        for a, col in shared.items():
            if not isinstance(col, dict) or not isinstance(col.get("b_ceiling"), int):
                continue
            if applicable and a not in applicable:
                continue
            ceiling = col["b_ceiling"]
            if rng is not None:
                ceiling = min(ceiling, rng[1])
            if task is not None and (task.get("target") or {}).get("kind") == "coordinate":
                target = task["target"]
                if target.get("a") == a and isinstance(target.get("b"), int):
                    ceiling = min(ceiling, target["b"])
            if ceiling <= 0:
                continue
            c_target = col.get("c_target")
            if abc_mod.rung_of(table, a, ceiling, c_target) is None:
                c_target = abc_mod.top_c(table, a, ceiling)
            cols[a] = {
                "b_ceiling": ceiling,
                "c_target": c_target,
                "route": col.get("route") or "synthesized per-actor ceiling",
            }
        if cols:
            synthesized.append({"actor": actor, "abc_columns": cols})
    if synthesized:
        direction["actors"] = synthesized
    _enforce_invite_seat_for_b8(current, direction, escalated_actors)
    return synthesized or None


def run_segment_set_direction(datadir, direction_path):
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    pipe_record = _pipeline_require(
        paths, seg_id, ("screened",), "segment set-direction"
    )
    if current.get("direction") or current.get("grains"):
        raise EngineError(
            "direction_already_set",
            "segment %s already has direction/grains" % seg_id,
        )
    # Direction is not stored yet. The seed-executor gate and the
    # constraint-field gate both apply. A segment that already has
    # direction or grains never reaches either one.
    _enforce_seed_executor_gate(current, paths)
    _enforce_constraint_field_gate(current, paths, "set-direction")

    payload = read_json(direction_path)
    require_object(payload, "direction file", code="invalid_segment")
    require_keys(payload, ("direction", "grains"), "direction file", code="invalid_segment")
    validate_direction(payload["direction"])
    _normalize_next_step_targets(payload)
    validate_grains(payload["grains"], current.get("start"), current.get("end"))
    seg_class, class_driver = _validate_segment_class_declaration(
        current, paths, payload
    )
    # v1.95: grain targets write scene/pressure only. With >=2
    # escalated actors, a grain target naming an actor (or carrying an
    # actor/presence field) pre-partitions the segment into
    # sequential slots at direction time — refused. Who is where
    # in which grain is each cabin's position decision at freeze.
    _escalated = ignition_mod.escalated_actor_set(current)
    for _a in ignition_mod.task_actors(current):
        if _a not in _escalated:
            _escalated.append(_a)
    if len(_escalated) >= 2:
        _names = {}
        for _a in _escalated:
            _doc = read_json_optional(paths.character(_a)) or {}
            _profile = ((_doc.get("profile") or {}).get("profile_text") or "")
            _name = _profile.split("｜")[0].strip()
            _names[_a] = [t for t in (_a, _name) if t and len(t) >= 2]
        for _grain in payload.get("grains") or []:
            if not isinstance(_grain, dict):
                continue
            for _field in ("actor", "actors", "present", "presence",
                           "assignee", "executor"):
                if _field in _grain:
                    raise EngineError(
                        "grain_actor_partition",
                        "grain %s carries %s: grain targets write "
                        "scene/pressure only and may not pre-assign "
                        "actors to grains" % (_grain.get("index"), _field),
                    )
            _text = "%s %s" % (_grain.get("window") or "",
                               _grain.get("target") or "")
            for _a, _tokens in _names.items():
                if any(t in _text for t in _tokens):
                    raise EngineError(
                        "grain_actor_partition",
                        "grain %s target names escalated actor %s: with "
                        "multiple executors the direction may not "
                        "partition grains by actor; simultaneity vs "
                        "sequencing emerges from cabin pricing, not "
                        "from the grain plan"
                        % (_grain.get("index"), _a),
                    )
    tendency_options = _validate_tendency_options(
        current, paths, payload, seg_class
    )

    rewalk = (pipe_record or {}).get("rewalk") or {}
    kept_grains = set(rewalk.get("kept_grains") or [])
    for pid in current["participants"]:
        cpath = paths.compartment(seg_id, str(pid))
        if cpath.is_file():
            compartment = read_json(cpath)
            for beat in compartment.get("frozen_beats") or []:
                if not isinstance(beat, dict) or beat.get("grain") not in kept_grains:
                    raise EngineError(
                        "generation_already_started",
                        "compartment %s already has frozen beats" % pid,
                    )

    checksum = _enforce_direction_inputs_gate(
        current, paths, based_on_inputs=payload.get("based_on_inputs")
    )
    # C12B is after the input-pack binding. A missing or stale pack still
    # fails as a C12A error. The new fields live on the direction object.
    _enforce_c12b_gate(current, paths, payload.get("direction"))
    # Existence-proof gate (2026-12-02): armed only here, at
    # set-direction certification, and placed with C12B after the
    # input-pack binding so grains, class, and pack errors keep their
    # precedence. Close and verify re-validate a stored record that
    # carries the proof keys without the requirement — no retroactive
    # findings on older directions.
    if isinstance(payload["direction"].get("abc_columns"), dict):
        _ctx = _abc_ctx(paths, current)
        if _ctx is None:
            raise EngineError(
                "abc_direction_invalid",
                "direction carries abc_columns but the dataset has no abc.json",
            )
        abc_mod.validate_direction_columns(
            _ctx["table"], payload["direction"], payload["grains"]
        )
        if direction_has_proof_fields(payload["direction"]):
            validate_direction_proof(payload["direction"], required=False)
    else:
        validate_direction_proof(payload["direction"], required=True)
    # Axis + pool direction gate (ceilings, pool cap,
    # meeting cap, entry applicable A), then the v1.88 ignition
    # hard gate: an unignited pool segment is daily; an ignited
    # segment's ceilings sit inside the entry b_range.
    _validate_direction_actors(current, paths, payload, seg_class)
    _enforce_axes_direction_gate(current, paths, payload)
    _enforce_ignition_direction_gate(current, paths, seg_class, payload)
    # v1.84 next_step gate: a participant whose latest outlook is
    # structured has a next_step the direction must aim at — the
    # direction record names, per such participant, how this
    # segment's grain targets answer it.
    _enforce_next_step_targets_gate(paths, current, payload["direction"])
    # Mechanism-families gate (2026-12-10): armed at the same point,
    # multi_escalated only — the direction must declare at least two
    # candidate mechanism families so the beat stage runs a real
    # mechanism competition (Q34(1)) instead of re-deriving one
    # family's extent ladder. Stored directions are never re-checked.
    _enforce_mechanism_families_gate(payload["direction"], seg_class)
    current["direction"] = copy.deepcopy(payload["direction"])
    current["grains"] = copy.deepcopy(payload["grains"])
    current["based_on_inputs"] = checksum
    current["segment_class"] = seg_class
    current["tendency_options"] = tendency_options
    if class_driver:
        current["class_driver"] = class_driver
    else:
        current.pop("class_driver", None)

    basis_file = paths.root / "work" / seg_id / "basis.json"
    basis = read_json_optional(basis_file) or {}
    basis["direction"] = copy.deepcopy(payload["direction"])

    _guard_basis(current.get("basis"), basis, segment=current)
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    tx.write_json(relpath("work", seg_id, "basis.json"), basis)
    if rewalk:
        _apply_rewalk_span_invalidation(
            tx, paths, seg_id, current, pipe_record, payload["grains"]
        )
    _pipeline_advance(
        tx,
        paths,
        seg_id,
        pipe_record,
        "directed",
        fields={"segment_class": seg_class, "class_driver": class_driver},
    )
    hashes = tx.commit()
    return {
        "segment_id": seg_id,
        "direction_set": True,
        "based_on_inputs": checksum,
    }, hashes, None


def _protagonist_libido(paths, current):
    """the protagonist's libido stock, read the way prolong reads protagonist_personal:
    currents_from_states over the params stock, protagonist first."""
    ids = [str(p) for p in current.get("participants") or []]
    currents = currents_from_states(
        ids, _load_personal_states(paths), _load_pairs_state(paths)
    )
    protagonist_id = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    protagonist_personal = currents["personal"].get(protagonist_id) or {}
    return int(protagonist_personal.get("libido") or 0)


def _eligible_entry_ids(current, paths, pool):
    """Entry-dice surface: the pool's escalated entries, with a
    requires_intimacy entry eligible only for a person already
    sharing an established intimacy layer with the protagonist
    (the seed executor qualification gate, retained at v1.88)."""
    established = None
    protagonist = None
    out = []
    for entry in ignition_mod.escalated_entries(pool):
        if entry.get("requires_intimacy") is True:
            if established is None:
                protagonist = _protagonist_id(current)
                established = _intimacy_established_pairs(paths, protagonist)
            if _seed_intimacy_gate_error(entry, established, protagonist) is not None:
                continue
        out.append(str(entry.get("id")))
    return out


def _order_inputs_for_pool(paths, current, pool_id, actor_ids):
    """Segment-start progress/obedience per candidate (v1.91).

    Progress is the pool main-A achieved coordinate; scene-coordinate
    pools read the pool scene coordinate. Obedience is protagonist->actor.
    """
    store = load_progression_store(paths.root)
    main_a = (config_mod.load_config(paths.root).get("pool_main_a") or {}).get(str(pool_id), "A2")
    protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    inputs = {}
    for actor in actor_ids:
        actor = str(actor)
        if str(pool_id) in (config_mod.load_config(paths.root).get("scene_coordinate_pools") or []):
            coord = (
                ((store.get("scene_coordinates") or {}).get("pool") or {})
                .get(actor, {})
                .get(main_a)
                or {}
            )
        else:
            coord = ((store.get("coordinates") or {}).get(actor) or {}).get(main_a) or {}
        b = coord.get("b") if isinstance(coord.get("b"), int) else 0
        c = coord.get("c") if isinstance(coord.get("c"), int) else 0
        inputs[actor] = {
            "progress": [b, c],
            "obedience": _obedience_toward(paths, actor, protagonist),
        }
    return inputs


def _pool_candidate_ids(pool, eligible, seat_candidates):
    ids = []
    for entry_id in eligible:
        entry = ignition_mod.entry_of(pool, entry_id) or {}
        rows = ignition_mod.entry_rows(entry)
        if rows:
            ids.extend(str(row["actor"]) for row in rows)
        else:
            ids.extend(str(s) for s in seat_candidates or [])
    return list(dict.fromkeys(ids))


def run_seed_screen(datadir):
    """Ignition judgment + multi-actor dice (v1.88, v1.91).

    Each attached pool rolls deterministically against
    p = 0.2 + 0.3 * libido/100; on ignition the program dices the
    entry and the actor set (progress-ordered rounds, encounter
    rows aside). Cast presence never filters eligibility. A pool
    whose entries have no rows and no pre-listed candidate seats
    is not hung at all (no record; the segment runs daily for
    that pool). A user_task with no named actors dices its actor
    set here from the scene candidates — at least one guaranteed,
    no ignition roll for the task itself.
    """
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    pipe_record = _pipeline_require(paths, seg_id, ("opened",), "seed screen")
    screening = current.get("seed_screening")
    if _screening_done(screening):
        raise EngineError("already_screened", "seed screen already recorded for this segment")

    seeds = read_json(paths.seeds)
    pools = require_list(seeds.get("pools"), "seeds.json pools", code="missing_fields")
    pool_index = {}
    for pool in pools:
        pool_index[str(pool.get("pool_id"))] = pool

    basis = current.get("basis") if isinstance(current.get("basis"), dict) else {}
    wanted = basis.get("seed_pools") or []
    if not isinstance(wanted, list):
        raise EngineError("invalid_segment", "basis.seed_pools must be a list")
    seat_candidates = basis.get("candidate_seats") or None

    libido = _protagonist_libido(paths, current)
    records = []
    results = []
    for pool_id in wanted:
        pool = pool_index.get(str(pool_id))
        if pool is None:
            raise EngineError("unknown_pool", "pool %s not in seeds.json" % pool_id)
        eligible = _eligible_entry_ids(current, paths, pool)
        surface = ignition_mod.entry_dice_surface(pool, eligible, seat_candidates)
        if not surface:
            # Empty-row pool with nobody pre-listed: not hung.
            continue
        candidate_ids = _pool_candidate_ids(pool, eligible, seat_candidates)
        order_inputs = _order_inputs_for_pool(paths, current, pool_id, candidate_ids)
        record = ignition_mod.draw_ignition(
            seg_id, pool, libido, eligible,
            order_inputs=order_inputs,
            seat_candidates=seat_candidates,
        )
        records.append(record)
        row = {
            "pool_id": record["pool"],
            "p": record["p"],
            "libido": record["libido"],
            "roll": record["roll"],
            "fired": record["fired"],
            "entry": record["entry"],
            "actor": record["actor"],
            "actors": list(record["actors"]),
            "order": copy.deepcopy(record["order"]),
            "rounds": record["rounds"],
            "truncated": list(record["truncated"]),
            "eligible": list(record["eligible"]),
        }
        if record.get("encounter"):
            row["encounter"] = copy.deepcopy(record["encounter"])
        if record.get("forced"):
            row["forced"] = True
        results.append(row)

    # user_task actor dice: unnamed task actors come from the scene
    # candidates (first attached pool's rows, else candidate seats,
    # else non-protagonist participants) through the same rounds.
    task = ignition_mod.task_record(current)
    if task is not None and not (task.get("actors") or []):
        protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
        scene_pool_id = None
        candidate_rows = []
        for pool_id in wanted:
            pool = pool_index.get(str(pool_id))
            if pool is None:
                continue
            eligible = _eligible_entry_ids(current, paths, pool)
            for entry_id in eligible:
                entry = ignition_mod.entry_of(pool, entry_id) or {}
                rows = [
                    row for row in ignition_mod.entry_rows(entry)
                    if row.get("encounter") is not True
                ]
                if rows:
                    scene_pool_id = str(pool_id)
                    candidate_rows = rows
                    break
            if candidate_rows:
                break
        if not candidate_rows and seat_candidates:
            scene_pool_id = str(wanted[0]) if wanted else "TASK"
            candidate_rows = [{"actor": str(s)} for s in seat_candidates]
        if not candidate_rows:
            scene_pool_id = "TASK"
            candidate_rows = [
                {"actor": str(pid)}
                for pid in current.get("participants") or []
                if str(pid) != protagonist
            ]
        if not candidate_rows:
            raise EngineError(
                "task_no_candidates",
                "user_task %s names no actors and the scene has no "
                "candidates to dice from" % task.get("task_id"),
            )
        order_inputs = _order_inputs_for_pool(
            paths, current, scene_pool_id,
            [str(row["actor"]) for row in candidate_rows],
        )
        order = ignition_mod.order_rows(candidate_rows, order_inputs)
        hits, rounds, forced = ignition_mod.run_rounds(
            seg_id, "TASK:%s" % task.get("task_id"), order
        )
        task["actors"] = hits[: ignition_mod.MAX_ACTORS]
        task["dice"] = {
            "pool": scene_pool_id,
            "order": order,
            "rounds": rounds,
            "truncated": hits[ignition_mod.MAX_ACTORS:],
        }
        if forced:
            task["dice"]["forced"] = True
        if not isinstance(current.get("basis"), dict):
            current["basis"] = {}
        current["basis"]["task"] = task

    screening_obj = {"completed": True, "pools": results}
    current["seed_screening"] = screening_obj
    if not isinstance(current.get("basis"), dict):
        current["basis"] = {}
    if records:
        current["basis"]["ignition"] = copy.deepcopy(records)
    else:
        current["basis"].pop("ignition", None)

    # v1.98 presence bound to ignition: now that the diced set (and
    # any task dice) is stamped, record who among the encounter-pool
    # candidates is absent and the objective notice for the protagonist.
    absent = presence_mod.stamp_absence(paths, current, seeds)

    work_basis = read_json_optional(paths.work_basis(seg_id)) or {}
    work_basis["seed_screening"] = copy.deepcopy(screening_obj)
    if records:
        work_basis["ignition"] = copy.deepcopy(records)
    else:
        work_basis.pop("ignition", None)
    if task is not None:
        work_basis["task"] = copy.deepcopy(task)
    if absent is not None:
        work_basis["absent_candidates"] = list(absent)
        work_basis["absence_notice"] = current["basis"].get("absence_notice")

    _guard_basis(current.get("basis"), work_basis, segment=current)
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    tx.write_json(relpath("work", seg_id, "basis.json"), work_basis)
    _pipeline_advance(tx, paths, seg_id, pipe_record, "screened")
    hashes = tx.commit()
    screen_result = {"screening": results, "ignition": records}
    if absent is not None:
        screen_result["absent_candidates"] = list(absent)
        screen_result["absence_notice"] = current["basis"].get(
            "absence_notice"
        )
    return screen_result, hashes, {
        "seed_screening": results
    }


def run_seed_select(datadir, selected_pairs, executor_pairs=None):
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    _pipeline_require(paths, seg_id, ("screened",), "seed select")
    screening = current.get("seed_screening")
    if not _screening_done(screening):
        raise EngineError("not_screened", "run seed screen before seed select")

    seeds = read_json(paths.seeds)
    pool_index = {str(p.get("pool_id")): p for p in seeds.get("pools") or []}
    pool_results = {str(r["pool_id"]): r for r in screening.get("pools") or []}
    executor_groups = _parse_executor_pairs(executor_pairs)

    if not selected_pairs:
        raise EngineError("invalid_selection", "no --selected pool_id=entry_id given")

    established = None
    for pair in selected_pairs:
        if "=" not in pair:
            continue
        want_pool, want_entry = pair.split("=", 1)
        pool = pool_index.get(want_pool.strip())
        if pool is None:
            continue
        for item in pool.get("entries") or []:
            if isinstance(item, dict) and str(item.get("id")) == want_entry.strip():
                if item.get("escalated") is not True:
                    raise EngineError(
                        "seed_entry_not_escalated",
                        "seed entry %s in pool %s is not an escalated entry; "
                        "a fired pool may only select escalated entries"
                        % (want_entry.strip(), want_pool.strip()),
                    )
                if item.get("requires_intimacy") is True:
                    if established is None:
                        established = _intimacy_established_pairs(
                            paths, _protagonist_id(current))
                    err = _seed_intimacy_gate_error(
                        item, established, _protagonist_id(current)
                    )
                    if err is not None:
                        raise err
                break

    applied = {}
    for pair in selected_pairs:
        if "=" not in pair:
            raise EngineError("invalid_selection", "expected pool_id=entry_id, got %s" % pair)
        pool_id, entry_id = pair.split("=", 1)
        pool_id = pool_id.strip()
        entry_id = entry_id.strip()
        rec = pool_results.get(pool_id)
        if rec is None:
            raise EngineError("unknown_pool", "pool %s was not screened" % pool_id)
        if not rec.get("fired"):
            raise EngineError("pool_not_fired", "pool %s did not fire" % pool_id)
        pool = pool_index.get(pool_id)
        if pool is None:
            raise EngineError("unknown_pool", "pool %s not in seeds.json" % pool_id)
        entry_ids = [str(e.get("id")) for e in pool.get("entries") or []]
        if entry_id not in entry_ids:
            raise EngineError("unknown_entry", "entry %s not in pool %s" % (entry_id, pool_id))
        # v1.88: the entry was diced at ignition; select confirms it,
        # it does not choose another. Legacy screening rows carry no
        # diced entry and select as before.
        diced_entry = rec.get("entry")
        if diced_entry is not None and entry_id != str(diced_entry):
            raise EngineError(
                "ignition_entry_mismatch",
                "pool %s ignited entry %s by dice; seed select cannot "
                "replace it with %s" % (pool_id, diced_entry, entry_id),
            )
        rec["selected"] = entry_id
        applied[pool_id] = entry_id

    executor_ids = {}
    for pool_id, ids in executor_groups:
        if pool_id not in applied:
            raise EngineError(
                "invalid_selection",
                "executors given for pool %s, which was not selected" % pool_id,
            )
        # v1.91: the diced actor set is the executor set;
        # --executors may only restate it (order-insensitive).
        diced_actors = pool_results[pool_id].get("actors")
        if not isinstance(diced_actors, list) or not diced_actors:
            diced_actor = pool_results[pool_id].get("actor")
            diced_actors = [str(diced_actor)] if diced_actor else []
        if diced_actors and sorted(str(i) for i in ids) != sorted(
            str(a) for a in diced_actors
        ):
            raise EngineError(
                "ignition_actor_mismatch",
                "pool %s ignited actors %s by dice; seed select cannot "
                "replace them with %s"
                % (pool_id, ",".join(map(str, diced_actors)), ",".join(ids)),
            )
        pool_results[pool_id]["executor_ids"] = list(ids)
        executor_ids[pool_id] = list(ids)
    for pool_id in applied:
        diced_actors = pool_results[pool_id].get("actors")
        if not isinstance(diced_actors, list) or not diced_actors:
            diced_actor = pool_results[pool_id].get("actor")
            diced_actors = [str(diced_actor)] if diced_actor else []
        if diced_actors and pool_id not in executor_ids:
            pool_results[pool_id]["executor_ids"] = [str(a) for a in diced_actors]
            executor_ids[pool_id] = [str(a) for a in diced_actors]

    current["seed_screening"] = screening
    work_basis = read_json_optional(paths.work_basis(seg_id)) or {}
    work_basis["seed_screening"] = copy.deepcopy(screening)

    _guard_basis(current.get("basis"), work_basis, segment=current)
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    tx.write_json(relpath("work", seg_id, "basis.json"), work_basis)
    hashes = tx.commit()
    result = {"selected": applied}
    if executor_ids:
        result["executor_ids"] = executor_ids
    return result, hashes, None


def _abc_direction_section(paths, current):
    """Direction-input abc section, sliced to the fired entry.

    Possible A columns and the B cap come from the fired entries'
    abc rows; a user_task segment with no fired entry keeps the
    whole table (slice undetermined); an unfired segment is daily
    direction, B0 cells only.
    """
    ctx = _abc_ctx(paths, current)
    if ctx is None:
        return None
    fired = [
        entry
        for _record, entry in _fired_entry_rows(current, paths)
        if entry is not None
    ]
    if fired:
        spec = {}
        for entry in fired:
            abc = entry.get("abc") or {}
            rows = abc.get("rows") or []
            a_keys = set(abc.get("a") or [])
            b_hi = 0
            rng = ignition_mod.entry_b_range(entry)
            if rng:
                b_hi = max(b_hi, rng[1])
            for row in rows:
                if isinstance(row, dict):
                    a_keys.update(row.get("a") or [])
                    row_rng = ignition_mod.row_b_range(row)
                    if row_rng:
                        b_hi = max(b_hi, row_rng[1])
            for a in a_keys:
                prev = spec.get(a) or {"b_lo": 0, "b_hi": 0, "c_cap": None}
                prev["b_hi"] = max(prev["b_hi"], b_hi)
                spec[a] = prev
        table = _abc_table_excerpt(ctx["table"], spec)
    elif ignition_mod.task_record(current) is not None:
        table = _abc_table_excerpt(ctx["table"])
    else:
        table = _abc_table_excerpt(
            ctx["table"],
            {a: {"b_lo": 0, "b_hi": 0, "c_cap": None} for a in abc_mod.A_KEYS},
        )
    return {
        "table_sha256": ctx["table_sha256"],
        "insiders_at_open": ctx["insiders"],
        "light_range": ctx["light_range"],
        "table": table,
    }


def _abc_actor_section(paths, current, actor):
    """One actor's abc slice: his direction columns only.

    A columns from direction.abc_columns union his own
    direction.actors row; B cells from his achieved b in that
    column to the column b_ceiling; rungs truncated at the
    column c_target (cell top when no c_target).
    """
    ctx = _abc_ctx(paths, current)
    if ctx is None:
        return None
    actor = str(actor)
    direction = current.get("direction") or {}
    columns = {}
    for source in (
        direction.get("abc_columns") or {},
        _direction_actor_columns(direction, actor),
    ):
        if isinstance(source, dict):
            for a, col in source.items():
                if isinstance(col, dict) and isinstance(
                    col.get("b_ceiling"), int
                ):
                    columns[str(a)] = col
    achieved = (ctx["coordinates"] or {}).get(actor) or {}
    spec = {}
    for a, col in columns.items():
        b_hi = col["b_ceiling"]
        coord = achieved.get(a) or {}
        b_lo = coord.get("b") if isinstance(coord.get("b"), int) else 0
        spec[a] = {
            "b_lo": min(b_lo, b_hi),
            "b_hi": b_hi,
            "c_cap": col.get("c_target")
            if isinstance(col.get("c_target"), int)
            else None,
        }
    return {
        "table_sha256": ctx["table_sha256"],
        "insiders_at_open": ctx["insiders"],
        "light_range": ctx["light_range"],
        "table": _abc_table_excerpt(ctx["table"], spec),
    }


def _progression_actor_slice(section, actor):
    """Progression block reduced to the recipient's own row."""
    if not isinstance(section, dict):
        return section
    actor = str(actor)
    sliced = {}
    for key, value in section.items():
        if key in (
            "pairs",
            "abc_coordinates",
            "axis_s_coordinates",
            "axis_z_coordinates",
        ) and isinstance(value, dict):
            sliced[key] = {actor: value[actor]} if actor in value else {}
        elif key == "scene_coordinates" and isinstance(value, dict):
            sliced[key] = {
                scene: {actor: per_actor[actor]}
                for scene, per_actor in value.items()
                if isinstance(per_actor, dict) and actor in per_actor
            }
        else:
            sliced[key] = value
    return sliced


def run_assemble_direction_inputs(datadir):
    """Build the direction-judgment input pack for the open segment.

    Runs after seed select (and after the constraint field is stored)
    and before set-direction. Overwriting the pack is allowed so the
    operator can refresh it when screening, participants, world
    version, or parameter state change. The checksum is what
    set-direction binds to.
    """
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    _pipeline_require(paths, seg_id, ("screened",), "assemble-direction-inputs")
    world = read_json(paths.world)
    seeds = read_json_optional(paths.seeds) or {}

    params_section = _direction_params_section(paths, current.get("participants"))
    compartment = _direction_compartment_section(paths, current)
    bsum, brows = constraint_checksum(paths, current)
    fingerprint = _direction_inputs_fingerprint(
        current, world, params_section, compartment["checksum"], bsum
    )
    # Cache order: slow-changing blocks first, per-segment
    # variables next, extracted tables last.
    precedent_rows, precedent_summary = _slice_precedent_index(
        _precedent_index(paths), current
    )
    body = {
        "precedent_index": precedent_rows,
        "precedent_summary": precedent_summary,
        "compartment": compartment,
        "params": params_section,
        "protagonist_state": _protagonist_state(current, paths, world),
        # v1.97 clothing: director layer reads every participant's
        # full layers (incl. inner) + registered weather, so route
        # grading cites collar/hem/waistband structure facts.
        "clothing": _clothing_section(paths, current, viewer=None),
        "ignition": ignition_mod.ignition_records(current),
        "fired_seeds": _fired_seed_records(current, seeds),
        "present_persons": _present_persons(current, paths, world),
        # v1.98: director layer sees who is absent so direction and
        # grains never write an undiced candidate onto the scene.
        "absent_candidates": presence_mod.absent_candidates(current),
        "absence_notice": (current.get("basis") or {}).get(
            "absence_notice"
        ),
        "behavior_constraints": brows,
        "progression": _progression_section_for(paths, current),
        "abc": _abc_direction_section(paths, current),
        "axes": _axes_direction_section(paths, current),
        "fingerprint": fingerprint,
    }
    checksum = _direction_inputs_checksum(body)
    pack = copy.deepcopy(body)
    pack["checksum"] = checksum

    work_basis = None
    if bsum is not None:
        if isinstance(current.get("basis"), dict):
            current["basis"]["behavior_constraints"] = copy.deepcopy(brows)
        work_basis = read_json_optional(paths.work_basis(seg_id)) or {}
        if not isinstance(work_basis, dict):
            work_basis = {}
        work_basis["behavior_constraints"] = copy.deepcopy(brows)
        _guard_basis(current.get("basis"), work_basis, segment=current)

    dest_rel = relpath("work", seg_id, "direction_inputs.json")
    tx = Transaction(datadir)
    tx.write_json(dest_rel, pack)
    if work_basis is not None:
        tx.write_json("segment_current.json", current)
        tx.write_json(relpath("work", seg_id, "basis.json"), work_basis)
    hashes = tx.commit()
    return {
        "segment_id": seg_id,
        "path": dest_rel,
        "checksum": checksum,
    }, hashes, None


def _require_prior_beats_certified(paths, seg_id, current, grain_no):
    """V21 sequential beats: in a multi-participant segment, a
    participant may derive only one grain at a time. Assembling or
    freezing grain k requires every earlier grain's beat to be
    certified, so the derivation is built on the other participants'
    already-decided performance in the earlier grains, never on an
    anticipation of them."""
    participants = current.get("participants") or []
    if len(participants) < 2:
        return
    record = _load_pipeline_record(paths, seg_id)
    if record is None:
        return
    if _effective_segment_class(paths, current, record) == "multi_daily":
        # Daily segments carry no beat records to certify, but the
        # one-grain-at-a-time discipline still holds: an earlier
        # grain must be frozen for every participant before a later
        # grain may be derived from its decided performance.
        for earlier in sorted(segment_grain_indexes(current)):
            if earlier >= grain_no:
                break
            if _pipeline_freeze_coverage(paths, current, only_grains={earlier}):
                raise EngineError(
                    "beat_not_sequential",
                    "grain %s of segment %s cannot be derived before "
                    "grain %s is frozen for every participant"
                    % (grain_no, seg_id, earlier),
                )
        return
    certified = set(record.get("beats_certified") or [])
    for earlier in sorted(segment_grain_indexes(current)):
        if earlier >= grain_no:
            break
        if earlier not in certified:
            raise EngineError(
                "beat_not_sequential",
                "grain %s of segment %s cannot be derived before grain "
                "%s is certified" % (grain_no, seg_id, earlier),
            )


def _perceived_phenomena(paths, current, character_id, grain_no):
    """Sleep phenomena from earlier grains for one participant's pack.

    The phenomena are read from the segment's stored compute
    document (recomputed at every stimulus filing) and injected by
    the program into the OTHER participants' packages: a sleeping
    subject's body response is a perceptible fact for whoever was
    awake in the scene, and it enters their derivations as program
    data, never as an executor's retelling. The subject's own
    package never carries the protagonist own phenomena (perception gate: the protagonist
    did not perceive them). Rows name the grain the phenomenon's
    stimulus fact started in; only grains before `grain_no` appear.
    """
    seg_id = str(current["segment_id"])
    compute_path = paths.work_compute(seg_id)
    if not compute_path.is_file():
        return []
    compute = read_json(compute_path)
    phenomena = compute.get("phenomena") or []
    if not phenomena:
        return []
    windows = _grain_windows(current)
    if not windows:
        return []
    stim_facts, _stim_claims = _read_stimulus_doc(
        paths, current, _all_characters(paths)
    )
    grain_of = fact_grain_map(stim_facts, windows)
    rows = []
    for item in phenomena:
        if str(item.get("subject")) == str(character_id):
            continue
        grain = grain_of.get(str(item.get("fact_id")))
        if grain is None or grain >= grain_no:
            continue
        row = dict(item)
        row["grain"] = grain
        rows.append(row)
    return rows


def _stage_for(paths, actor, protagonist=None):
    """Configured stage for one stage-gated actor.

    Thresholds/labels come from config.stage_gated_actors[actor]
    ({stage_label: obedience_threshold}); stage is the highest
    threshold met, or "not_started".
    """
    if protagonist is None:
        protagonist = config_mod.protagonist_id(paths.root)
    thresholds = (config_mod.load_config(paths.root).get("stage_gated_actors") or {}).get(str(actor)) or {}
    thresholds = {str(k): v for k, v in thresholds.items() if isinstance(v,(int,float)) and not isinstance(v,bool)}
    obedience = _obedience_toward(paths, actor, protagonist)
    stage = "not_started"
    for label, threshold in sorted(thresholds.items(), key=lambda kv: kv[1]):
        if obedience >= threshold:
            stage = label
    return {"obedience": obedience, "stage": stage, "thresholds": thresholds}


def run_assemble(datadir, character_id, grain_no, supersede=False):
    paths = Paths(datadir)
    _require_datadir(paths)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    grain_no = _grain_no(grain_no)
    _require_participant(current, character_id)
    presence_mod.enforce_not_absent(current, character_id, "assemble")
    _enforce_constraint_field_gate(current, paths, "assemble")
    _require_direction_set(current)
    _pipeline_require(paths, seg_id, ("directed",), "assemble")
    _require_prior_beats_certified(paths, seg_id, current, grain_no)

    if not paths.preamble.is_file():
        raise EngineError("missing_preamble", str(paths.preamble))
    preamble = read_text(paths.preamble)
    if preamble == "":
        raise EngineError("missing_preamble", "preamble is empty")

    character = read_json(paths.character(character_id))
    compartment_path = paths.compartment(seg_id, character_id)
    if not compartment_path.is_file():
        raise EngineError("missing_compartment", str(compartment_path))
    compartment = read_json(compartment_path)
    _assert_compartment_schema(compartment, character_id)

    profile = character.get("profile")
    if not isinstance(profile, dict):
        raise EngineError("missing_fields", "character profile missing")
    if "psych_state" not in character:
        raise EngineError("missing_fields", "character psych_state missing")
    if not isinstance(character.get("relations"), dict):
        raise EngineError("missing_fields", "character relations missing")

    world = read_json(paths.world)
    validate_drive_provenance(
        _iter_segment_drives(paths, seg_id),
        _load_characters_for_work(paths, seg_id, extra={str(character_id): character}),
        world,
    )

    preamble_sha = sha256_text(preamble)
    # v1.80 consumption contract: history reaches the package only
    # through the fixed seats, filled by index queries over the record
    # store. The character's whole memory array is never dumped again.
    root_cockpit = None
    if paths.protagonist_compartment(str(character_id)).is_file():
        root_cockpit = read_cockpit(paths, str(character_id))
    seats = build_seats(
        paths,
        str(character_id),
        [str(p) for p in current.get("participants") or []],
        cockpit=root_cockpit,
    )
    # Pack extraction: sections are extracted per recipient, never
    # dumped whole. The protagonist's pack carries no director
    # material (no tendency_options / progression / abc / axes /
    # gate trace); an actor's pack carries only his own progression
    # row, his direction-column abc slice, and his s/z rung slice
    # (no axes section at all without a ceiling). Key order is
    # cache order: static identity first, slow-changing blocks
    # next, per-grain variables last.
    is_protagonist = str(character_id) == (
        _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    )
    parts = {}
    parts["preamble_ref"] = "rules/preamble.txt"
    parts["preamble_sha256"] = preamble_sha
    parts["profile"] = copy.deepcopy(profile)
    parts["relations"] = copy.deepcopy(character.get("relations"))
    parts["psych_state"] = character.get("psych_state")
    parts["seats"] = seats
    parts["compartment"] = {
        # Blind freeze (v1.95): same-grain (or later) ledger
        # entries never enter a derivation package, even if a
        # stock relay left them there.
        "ledger": [
            copy.deepcopy(item)
            for item in (compartment.get("ledger") or [])
            if not (isinstance(item, dict)
                    and isinstance(item.get("grain"), int)
                    and item["grain"] >= grain_no)
        ],
        "drives": copy.deepcopy(compartment.get("drives") or []),
        "frozen_beats": copy.deepcopy(compartment.get("frozen_beats") or []),
    }
    # v1.97 clothing: own full layers; other participants outer
    # layers only (inner layers data-invisible until declared
    # visible to this viewer today).
    parts["clothing"] = _clothing_section(
        paths, current, viewer=str(character_id))
    parts["character_id"] = str(character_id)
    parts["grain"] = grain_no
    package = parts
    # v1.98: the objective absence fact enters the protagonist's cabin only —
    # who is not there, plus at most the stand-in's role. No other
    # cabin receives it, and it carries no reason or pricing.
    # v2.1: cabin pack carries band labels, never parameter numbers.
    if (current.get("basis") or {}).get("param_version") in ("2.1", "2.2"):
        from engine.channels import body_bands, scene_tension, tension_band, observation_required
        _store = load_progression_store(paths.root)
        _protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
        _track_cfg = config_mod.load_config(paths.root).get("development_track") or {}
        _units = ((_store.get("development_track") or {}).get(_protagonist) or {}).get("units", _track_cfg.get("initial", 0))
        _personal = _load_personal_states(paths)
        _protagonist_current = (_personal.get(_protagonist) or {}).get("current") or {}
        _direction = current.get("direction") or {}
        _cols = _direction.get("abc_columns") or {}
        _tensions = []
        _table, _ = abc_mod.load_table(paths.root)
        for _a, _col in _cols.items():
            if isinstance(_col, dict) and _col.get("b_ceiling"):
                _tensions.append(scene_tension(
                    _a, _col["b_ceiling"], _col.get("c_target") or 0,
                    abc_mod.top_c(_table, _a, _col["b_ceiling"]) if _table else None))
        _tension = max(_tensions) if _tensions else 20
        if is_protagonist:
            package["body_bands"] = body_bands(_protagonist_current, _units)
            package["observation_density"] = {
                "band": tension_band(_tension),
                "required_tags": observation_required(_tension),
            }
        else:
            from engine.channels import track_developed as _track_developed
            package["perceived_labels"] = {
                "track_response": "adapted" if _track_developed(_units) else "strong_response",
            }
    _notice = (current.get("basis") or {}).get("absence_notice")
    if _notice and is_protagonist:
        package["absence_notice"] = _notice
    beh_doc = load_document(paths)
    if beh_doc is not None:
        package["visible_behaviors"] = visible_behaviors(beh_doc, str(character_id))
    perceived = _perceived_phenomena(paths, current, str(character_id), grain_no)
    if perceived:
        package["perceived_phenomena"] = perceived
    # v2.0 dialogue memory: the protagonist conversation with the user is the protagonist
    # experience. Recent rounds enter the protagonist package only, time-stamped,
    # and only into grains starting after the dialogue's game time.
    if is_protagonist:
        _dialogue = cabin_mod.dialogue_memory_for_grain(
            paths, current, grain_no)
        if _dialogue:
            package["dialogue_memory"] = _dialogue
        # Self-knowledge: basic facts the protagonist necessarily
        # knows (own identity/workplace, household and relation positioning),
        # extracted from the protagonist archive -- memory base, not parameters.
        package["self_knowledge"] = self_knowledge_mod.build_self_knowledge(
            datadir, protagonist=str(character_id))
    else:
        package["tendency_options"] = copy.deepcopy(
            current.get("tendency_options") or [])
        package["progression"] = _progression_actor_slice(
            _progression_section_for(paths, current), character_id)
        if str(character_id) in (config_mod.load_config(paths.root).get("stage_gated_actors") or {}):
            # The gated actor's stage is program-computed from the
            # standing obedience pair value and pushed into his
            # package; adjudication reads the stage, nobody has to
            # remember the thresholds.
            package["progression"]["stage"] = _stage_for(
                paths, str(character_id), _protagonist_id(current))
        package["abc"] = _abc_actor_section(paths, current, character_id)
        _axes = _axes_section(paths, current, actor=character_id)
        if _axes is not None:
            package["axes"] = _axes
    _ORDER = (
        "preamble_ref", "preamble_sha256", "profile", "relations",
        "self_knowledge", "psych_state", "seats", "compartment",
        "clothing", "character_id", "grain", "body_bands",
        "observation_density", "perceived_labels", "absence_notice",
        "visible_behaviors", "perceived_phenomena", "dialogue_memory",
        "tendency_options", "progression", "abc", "axes",
    )
    package = {key: parts[key] for key in _ORDER if key in parts}
    package.update(
        {key: value for key, value in parts.items() if key not in package})
    # Pushed_response gate trace: the mandatory refs this actor's
    # first-grain intent must answer, determined here from the
    # seats actually pushed. Stored validation-side
    # (work/<seg>/package_refs/), never in the derivation pack.
    pushed_refs = {
        "character_id": str(character_id),
        "grain": grain_no,
        "pushed_mandatory_refs": mandatory_response_refs(seats),
    }

    dest_rel = relpath("work", seg_id, "packages", "%s__g%s.json" % (character_id, grain_no))
    dest = paths.package(seg_id, character_id, grain_no)
    tx = Transaction(datadir)
    if dest.exists():
        if not supersede:
            raise EngineError("package_exists", dest_rel)
        old = dest.read_bytes()
        superseded_rel = _next_superseded_rel(dest, paths)
        tx.write_bytes(superseded_rel, old)
    tx.write_json(dest_rel, package)
    tx.write_json(
        relpath("work", seg_id, "package_refs",
                "%s__g%s.json" % (character_id, grain_no)),
        pushed_refs,
    )
    hashes = tx.commit()
    return {
        "package": dest_rel,
        "preamble_sha256": preamble_sha,
        "character_id": str(character_id),
        "grain": grain_no,
    }, hashes, None


def run_freeze(datadir, character_id, grain_no, intent_path):
    paths = Paths(datadir)
    _require_datadir(paths)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    grain_no = _grain_no(grain_no)
    _require_participant(current, character_id)
    presence_mod.enforce_not_absent(current, character_id, "freeze")
    _require_direction_set(current)
    _pipeline_require(paths, seg_id, ("directed",), "freeze")
    _require_prior_beats_certified(paths, seg_id, current, grain_no)

    intent = read_json(intent_path)
    validate_intent(intent)
    # v2.1 observation gate: the protagonist intent carries observation_tags per
    # the pack's density requirement.
    if ((current.get("basis") or {}).get("param_version") in ("2.1", "2.2")
            and str(character_id) == (_protagonist_id(current) or config_mod.protagonist_id(paths.root))):
        _pkg_path = paths.package(seg_id, str(character_id), grain_no)
        _required = 0
        if _pkg_path.is_file():
            _pkg = read_json(_pkg_path)
            _required = int((_pkg.get("observation_density") or {}).get("required_tags") or 0)
        _tags = intent.get("observation_tags") or []
        if len(_tags) < _required:
            raise EngineError(
                "observation_tags_missing",
                "intent of %s grain %s carries %s observation_tags, "
                "scene tension density requires >= %s"
                % (character_id, grain_no, len(_tags), _required))
    # v1.98: an undiced encounter candidate is absent; no intent may
    # file the actor present or co-present.
    if isinstance(intent.get("presence"), dict):
        presence_mod.enforce_present_list(
            current, intent["presence"].get("present"), "intent.presence"
        )
    if isinstance(intent.get("position"), dict):
        presence_mod.enforce_present_list(
            current,
            intent["position"].get("co_present"),
            "intent.position.co_present",
        )
    # v1.97 clothing_leak: an intent may not name another
    # participant's inner-layer item that is not visible to the
    # intent's owner today.
    _clothing_leak_check(
        paths, current, str(character_id),
        json.dumps(intent, ensure_ascii=False),
        "intent %s g%s" % (character_id, grain_no),
    )
    # v1.87: presence declaration + intent target coordinate are
    # executor-declared facts, validated against the table here and
    # frozen with the beat; A itself is computed at certification.
    if intent.get("presence") is not None or intent.get("abc_target") is not None:
        _ctx = _abc_ctx(paths, current)
        if _ctx is None and intent.get("abc_target") is not None:
            raise EngineError(
                "abc_presence_invalid",
                "intent carries abc fields but the dataset has no abc.json",
            )
        if intent.get("presence") is not None:
            if _ctx is not None:
                intent["presence"] = abc_mod.validate_presence(
                    intent["presence"],
                    [str(p) for p in current.get("participants") or []],
                    _ctx.get("light_range"),
                    what="intent.presence",
                )
            else:
                # No ABC table: presence still bounds the ledger
                # relay, so validate its shape directly.
                _pres = intent["presence"]
                if not isinstance(_pres, dict) or not isinstance(
                    _pres.get("present"), list
                ):
                    raise EngineError(
                        "invalid_intent",
                        "intent.presence.present must be a list",
                    )
                _roster = [str(p) for p in current.get("participants") or []]
                _present = [str(p) for p in _pres["present"]]
                if str(character_id) not in _present or any(
                    p not in _roster for p in _present
                ):
                    raise EngineError(
                        "invalid_intent",
                        "intent.presence.present must name %s and only "
                        "segment participants" % character_id,
                    )
                intent["presence"] = dict(_pres, present=_present)
        if intent.get("abc_target") is not None:
            intent["abc_target"] = abc_mod.validate_coordinate(
                _ctx["table"], intent["abc_target"], "intent.abc_target"
            )
            # An unignited pool segment takes no escalated target.
            _records = ignition_mod.ignition_records(current)
            if (
                _records
                and not ignition_mod.fired_records(current)
                and ignition_mod.task_record(current) is None
                and intent["abc_target"]["b"] > 0
            ):
                raise EngineError(
                    "ignition_not_fired",
                    "segment %s did not ignite; escalated abc_target %s is "
                    "refused" % (seg_id, intent["abc_target"]),
                )
    # v1.89: intent S/Z targets are declared facts, validated
    # against the direction ceilings here and frozen with the beat.
    for axis, prefix, maximum in (("s", "S", ss_mod.axis_s_max(_axes_ctx(paths, current)["axis_s_table"]) or 999), ("z", "Z", ss_mod.axis_z_max(_axes_ctx(paths, current)["axis_z_table"]) or 999)):
        key = "%s_target" % axis
        if intent.get(key) is None:
            continue
        rung = ss_mod.parse_rung(intent[key], prefix, maximum, "intent.%s" % key)
        intent[key] = "%s%s" % (prefix, rung)
        _records = ignition_mod.ignition_records(current)
        if (
            _records
            and not ignition_mod.fired_records(current)
            and ignition_mod.task_record(current) is None
        ):
            raise EngineError(
                "ignition_not_fired",
                "segment %s did not ignite; escalated %s %s is refused"
                % (seg_id, key, intent[key]),
            )
        _ctx = _axes_ctx(paths, current)
        ceilings = _ctx["s_ceilings"] if axis == "s" else _ctx["z_ceilings"]
        ceiling = ceilings.get(str(character_id), ceilings.get("*"))
        if ceiling is not None and rung > ceiling:
            raise EngineError(
                "axes_ceiling_exceeded",
                "intent.%s %s exceeds direction %s_ceiling %s%s"
                % (key, intent[key], axis, prefix, ceiling),
            )
    freeze_coverage = None
    # v1.84 pushed_response gate: on the segment's first grain, an
    # actor whose package pushed mandatory records (the actor's day_reflection
    # sub-items, the actor's structured outlook's next_step) must answer every
    # one of them in the intent — consumption is a record shape, not a
    # citation hope. Later grains are not re-charged.
    first_grain = min(segment_grain_indexes(current) or [grain_no])
    if grain_no == first_grain:
        mandatory = None
        # The gate trace lives validation-side (package_refs/), not
        # in the derivation pack; stock packages still carry it
        # inline and stay readable.
        ref_path = paths.package_ref(seg_id, str(character_id), grain_no)
        if ref_path.is_file():
            ref_doc = read_json(ref_path)
            if isinstance(ref_doc.get("pushed_mandatory_refs"), list):
                mandatory = [str(r) for r in ref_doc["pushed_mandatory_refs"]]
        if mandatory is None:
            package_path = paths.package(seg_id, str(character_id), grain_no)
            if package_path.is_file():
                package_doc = read_json(package_path)
                if isinstance(package_doc.get("pushed_mandatory_refs"), list):
                    mandatory = [
                        str(r) for r in package_doc["pushed_mandatory_refs"]
                    ]
        if mandatory is None:
            root_cockpit = None
            if paths.protagonist_compartment(str(character_id)).is_file():
                root_cockpit = read_cockpit(paths, str(character_id))
            mandatory = mandatory_response_refs(
                build_seats(
                    paths,
                    str(character_id),
                    [str(p) for p in current.get("participants") or []],
                    cockpit=root_cockpit,
                )
            )
        if mandatory:
            answered = {
                str(entry.get("ref"))
                for entry in (intent.get("pushed_response") or [])
                if isinstance(entry, dict)
            }
            missing = [ref for ref in mandatory if ref not in answered]
            if missing:
                raise EngineError(
                    "pushed_response_missing",
                    "intent of %s grain %s does not respond to pushed "
                    "record(s): %s — every pushed day_reflection sub-item "
                    "and the outlook next_step must be answered with "
                    "acted_on / repriced / not_applicable"
                    % (character_id, grain_no, ", ".join(missing)),
                )
            freeze_coverage = {str(character_id): sorted(mandatory)}
    basis_refs = intent.get("basis_refs")
    if basis_refs is not None:
        require_list(basis_refs, "intent basis_refs", code="invalid_intent")
        package_path = paths.package(seg_id, str(character_id), grain_no)
        if not package_path.is_file():
            raise EngineError(
                "basis_refs_invalid",
                "basis_refs cited but no package for %s grain %s"
                % (character_id, grain_no),
            )
        package = read_json(package_path)
        allowed = seat_record_ids(package.get("seats") or {})
        for ref in basis_refs:
            if not isinstance(ref, str) or ref not in allowed:
                raise EngineError(
                    "basis_refs_invalid",
                    "basis_refs names %s, which this grain's package did "
                    "not push" % (ref,),
                )
    attempts = intent.get("tendency_attempts")
    if attempts is not None:
        require_list(attempts, "intent tendency_attempts", code="invalid_intent")
        declared_options = {
            item.get("entry_id")
            for item in current.get("tendency_options") or []
            if isinstance(item, dict)
        }
        for i, attempt in enumerate(attempts):
            awhat = "tendency_attempts[%s]" % i
            require_object(attempt, awhat, code="invalid_intent")
            require_keys(
                attempt, ("option_id", "basis"), awhat, code="invalid_intent"
            )
            if attempt["option_id"] not in declared_options:
                raise EngineError(
                    "invalid_intent",
                    "%s names tendency option %s, which the direction did "
                    "not declare" % (awhat, attempt["option_id"]),
                )
            basis_text = attempt["basis"]
            if not isinstance(basis_text, str) or not basis_text.strip():
                raise EngineError("invalid_intent", "%s.basis is empty" % awhat)

    participants = [str(p) for p in current["participants"]]
    # Director-layer leak fix (2026-12-16, D24-T3 audit): the ledger
    # relay must not broadcast perceivable actions to every roster
    # member. Recipients are only those the source's presence filing
    # puts in the same place this grain; with >2 participants a
    # presence filing is required so the relay surface is declared,
    # never guessed. A two-person intent without presence keeps the
    # legacy reading (the other participant is present).
    presence = intent.get("presence")
    _absent_n = len(presence_mod.absent_candidates(current) or [])
    if presence is None and len(participants) - _absent_n > 2:
        raise EngineError(
            "invalid_intent",
            "intent.presence is required with more than two "
            "participants: the ledger relay only reaches participants "
            "filed present with %s this grain" % character_id,
        )
    _DIRECTOR_META = (
        "ignition", "diced", "direction ceiling", "abc_columns", "b_ceiling",
        "landed coordinate", "class_driver", "seed_pools",
    )
    for item in intent["perceivable"]:
        for term in _DIRECTOR_META:
            if term in item["text"]:
                raise EngineError(
                    "invalid_intent",
                    "perceivable text carries director-layer term %r: "
                    "only the publicly observable layer may be relayed"
                    % term,
                )
    compartments = {}
    for pid in participants:
        cpath = paths.compartment(seg_id, pid)
        if not cpath.is_file():
            raise EngineError("missing_compartment", str(cpath))
        compartments[pid] = read_json(cpath)
        _assert_compartment_schema(compartments[pid], pid)

    # v1.95 blind freeze + position filing. With >=2 diced
    # executors, every participant files the actor's own position decision
    # {location, co_present} and each diced actor prices the other
    # diced actors as witnesses by public relation — before seeing
    # anyone else's same-grain intent. Presence at certification is
    # aggregated from these filings, never authored as a schedule.
    diced = ignition_mod.escalated_actor_set(current)
    position = intent.get("position")
    if len(diced) >= 2:
        if not isinstance(position, dict) or not str(
            position.get("location") or "").strip() or not isinstance(
            position.get("co_present"), list):
            raise EngineError(
                "invalid_intent",
                "intent.position {location, co_present} is required "
                "with %s diced executors: presence is aggregated "
                "from each person's own position decision"
                % len(diced),
            )
        co = [str(x) for x in position["co_present"]]
        if any(x not in participants or x == str(character_id) for x in co):
            raise EngineError(
                "invalid_intent",
                "intent.position.co_present must name other segment "
                "participants physically with %s" % character_id,
            )
        position = {"location": str(position["location"]).strip(),
                    "co_present": co}
        if str(character_id) in diced:
            pricing = intent.get("witness_pricing")
            covered = {}
            if isinstance(pricing, list):
                for entry in pricing:
                    if isinstance(entry, dict):
                        covered[str(entry.get("witness"))] = entry
            for other in diced:
                if other == str(character_id):
                    continue
                entry = covered.get(other)
                if entry is None or any(
                    not isinstance(entry.get(k), str)
                    or not entry[k].strip()
                    for k in ("public_relation", "channel", "basis")
                ):
                    raise EngineError(
                        "witness_pricing_missing",
                        "intent of %s carries no witness_pricing for "
                        "co-diced %s: price the actor as a witness from the "
                        "public identity relation (conditional on "
                        "co-presence), never from knowledge of the actor's "
                        "behavior" % (character_id, other),
                    )
    beat = {
        "grain": grain_no,
        "action_segment": intent["action_segment"],
        "perceivable": copy.deepcopy(intent["perceivable"]),
        "citations": copy.deepcopy(intent["citations"]),
        "tendency_attempts": copy.deepcopy(intent.get("tendency_attempts") or []),
        "basis_refs": copy.deepcopy(intent.get("basis_refs") or []),
        "presence": copy.deepcopy(intent.get("presence")),
        "abc_target": copy.deepcopy(intent.get("abc_target")),
        "position": copy.deepcopy(position),
        "witness_pricing": copy.deepcopy(intent.get("witness_pricing")),
        "observation_tags": copy.deepcopy(intent.get("observation_tags") or []),
        "duration_form": intent.get("duration_form"),
    }
    compartments[str(character_id)].setdefault("frozen_beats", []).append(beat)
    # Blind freeze (v1.95): perceivable actions are NOT relayed at
    # freeze time. Same-grain intents are mutually invisible; the
    # relay runs at beat certification (_relay_grain_perceivable),
    # after every participant has frozen this grain. Sequential
    # freezing therefore cannot turn into sequential deciding.

    tx = Transaction(datadir)
    for pid, comp in compartments.items():
        tx.write_json(relpath("work", seg_id, "compartments", "%s.json" % pid), comp)
    if freeze_coverage:
        # Coverage state lives in the pipeline record: the engine
        # itself notes which actors answered their pushed records on
        # the first grain.
        record = _load_pipeline_record(paths, seg_id)
        if record is not None:
            record = copy.deepcopy(record)
            coverage = dict(record.get("pushed_coverage") or {})
            coverage.update(freeze_coverage)
            record["pushed_coverage"] = coverage
            tx.write_json(relpath("work", seg_id, "pipeline.json"), record)
    hashes = tx.commit()
    return {
        "character_id": str(character_id),
        "grain": grain_no,
        "frozen_beats": len(compartments[str(character_id)]["frozen_beats"]),
    }, hashes, None


def _validate_frozen_basis_refs(paths, seg_id, participants, only_grains=None):
    """Recheck frozen intents' basis_refs against their grain packages.

    Freeze already gates each citation; certification re-checks so a
    package superseded between freeze and beats cannot smuggle a
    citation the beat layer never saw pushed.
    """
    for pid in participants:
        cpath = paths.compartment(seg_id, pid)
        if not cpath.is_file():
            continue
        compartment = read_json(cpath)
        for beat in compartment.get("frozen_beats") or []:
            refs = beat.get("basis_refs") or []
            if not refs:
                continue
            grain_no = beat.get("grain")
            if only_grains is not None and grain_no not in only_grains:
                continue
            package_path = paths.package(seg_id, pid, grain_no)
            if not package_path.is_file():
                raise EngineError(
                    "basis_refs_invalid",
                    "frozen beat of %s grain %s cites records but its "
                    "package is missing" % (pid, grain_no),
                )
            package = read_json(package_path)
            allowed = seat_record_ids(package.get("seats") or {})
            for ref in refs:
                if ref not in allowed:
                    raise EngineError(
                        "basis_refs_invalid",
                        "frozen beat of %s grain %s cites %s, which the "
                        "package did not push" % (pid, grain_no, ref),
                    )


def _frozen_beat_of(paths, seg_id, pid, grain_no):
    comp = read_json_optional(paths.compartment(seg_id, pid)) or {}
    for beat in comp.get("frozen_beats") or []:
        if isinstance(beat, dict) and beat.get("grain") == grain_no:
            return beat
    return None


def _aggregate_presence(paths, seg_id, participants, grain_no, record,
                        absent=()):
    """Presence from position filings (v1.95), not authored schedule.

    When every participant filed intent.position this grain, the
    scene roster is the protagonist plus everyone whose own filing
    puts the actor with the protagonist (or hers with the actor). A beat record whose
    presence.present disagrees is refused; a record with no
    presence gets the aggregated roster (door/light from the filed
    presence of the protagonist's intent, else defaults).
    """
    # v1.98: absent candidates file no position and never enter the
    # aggregated roster.
    absent = {str(x) for x in absent or []}
    positions = {}
    for pid in participants:
        if pid in absent:
            continue
        beat = _frozen_beat_of(paths, seg_id, pid, grain_no)
        pos = (beat or {}).get("position")
        if not isinstance(pos, dict):
            return None
        positions[pid] = pos
    protagonist = participants[0]
    present = [protagonist]
    for pid in participants[1:]:
        if pid in absent:
            continue
        if (protagonist in (positions[pid].get("co_present") or [])
                or pid in (positions[protagonist].get("co_present") or [])):
            present.append(pid)
    filed = record.get("presence")
    if isinstance(filed, dict) and filed.get("present") is not None:
        if sorted(str(x) for x in filed["present"]) != sorted(present):
            raise EngineError(
                "presence_not_aggregated",
                "grain %s presence.present %s disagrees with the "
                "roster aggregated from position filings %s; presence "
                "is each person's position decision summed, not an "
                "authored schedule"
                % (grain_no, filed["present"], present),
            )
        return present
    base = {}
    pbeat = _frozen_beat_of(paths, seg_id, protagonist, grain_no) or {}
    if isinstance(pbeat.get("presence"), dict):
        base = pbeat["presence"]
    record["presence"] = {
        "present": present,
        "light_count": base.get("light_count", 0),
        "door": base.get("door", "unlocked"),
    }
    if base.get("sub_space"):
        record["presence"]["sub_space"] = base["sub_space"]
    return present


def _relay_grain_perceivable(tx, paths, seg_id, participants, grain_no,
                             absent=()):
    """Relay one certified grain's perceivable actions (v1.95).

    Runs at beat certification, after every participant froze the
    grain blind. Recipients are bounded by the source's presence
    filing (position co_present when filed, else presence.present,
    else the legacy two-person reading). Idempotent per grain:
    previously relayed entries for the grain are replaced.
    """
    compartments = {}
    for pid in participants:
        comp = read_json_optional(paths.compartment(seg_id, pid))
        if comp is None:
            return
        comp = copy.deepcopy(comp)
        comp["ledger"] = [
            item for item in (comp.get("ledger") or [])
            if not (isinstance(item, dict)
                    and item.get("grain") == grain_no
                    and item.get("relayed_after_certification"))
        ]
        compartments[pid] = comp
    for pid in participants:
        beat = None
        for fb in compartments[pid].get("frozen_beats") or []:
            if isinstance(fb, dict) and fb.get("grain") == grain_no:
                beat = fb
                break
        if beat is None:
            continue
        pos = beat.get("position")
        if isinstance(pos, dict) and isinstance(pos.get("co_present"), list):
            recipients = [x for x in pos["co_present"] if x in participants]
        elif isinstance(beat.get("presence"), dict):
            recipients = [
                x for x in (beat["presence"].get("present") or [])
                if x in participants and x != pid
            ]
        else:
            recipients = [x for x in participants if x != pid]
        # v1.98: absent candidates receive no relay; they were not
        # there and keep no ledger of the scene.
        _absent = {str(x) for x in absent or []}
        recipients = [x for x in recipients if x not in _absent]
        items = [
            {
                "kind": item["kind"],
                "text": item["text"],
                "source_character": pid,
                "grain": grain_no,
                "relayed_after_certification": True,
            }
            for item in (beat.get("perceivable") or [])
            if isinstance(item, dict) and item.get("text")
        ]
        for rid in recipients:
            compartments[rid].setdefault("ledger", []).extend(
                copy.deepcopy(items))
    for pid, comp in compartments.items():
        tx.write_json(
            relpath("work", seg_id, "compartments", "%s.json" % pid), comp)



def _validate_inner_visible(paths, current, finalized, tx):
    """Inner-layer visibility conversion declarations.

    A beat record may carry inner_visible [{viewer, owner,
    layer, basis}].  The basis must name a visibility condition
   holds this beat (exposure landing, changing in shared presence,
    garment moved aside and witnessed); viewer and owner must both
    be present this beat when presence is declared.  Valid rows are
    recorded in weather.json visibility for the date, so later
    grains and later segments today read the layer as visible to
    that viewer; the registry resets at the next weather register.
    """
    rows = []
    for rec in finalized:
        if isinstance(rec, dict) and rec.get("inner_visible"):
            rows.extend(rec["inner_visible"])
    if not rows:
        return
    participants = [str(x) for x in (current.get("participants") or [])]
    keywords = ("exposed", "changed clothes", "moved aside", "witnessed", "removed", "uncovered", "same room", "saw")
    landed_exposure = False
    for rec in finalized:
        for row in ignition_mod.landed_rows(rec) if isinstance(rec, dict) else []:
            if isinstance(row, dict) and isinstance(row.get("b"), int) and row["b"] >= 4:
                landed_exposure = True
    presence = None
    for rec in finalized:
        if isinstance(rec, dict) and isinstance(rec.get("presence"), dict):
            presence = rec["presence"].get("present")
    date_str = _clothing_date(paths, current)
    weather_doc = clothing_mod.load_weather(paths.root) or {}
    visibility = weather_doc.setdefault("visibility", {})
    today = visibility.setdefault(date_str, [])
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise EngineError("clothing_invalid", "inner_visible[%s] must be an object" % i)
        viewer, owner, layer = row.get("viewer"), row.get("owner"), row.get("layer")
        basis = row.get("basis")
        if viewer not in participants or owner not in participants or viewer == owner:
            raise EngineError(
                "clothing_invalid",
                "inner_visible[%s] viewer/owner must be distinct participants" % i,
            )
        if layer not in clothing_mod.inner_layers():
            raise EngineError(
                "clothing_invalid",
                "inner_visible[%s].layer must be a configured inner layer" % i,
            )
        if not isinstance(basis, str) or not basis.strip():
            raise EngineError(
                "inner_visible_basis_missing",
                "inner_visible[%s] needs a basis naming the visibility "
                "condition holds this beat" % i,
            )
        if not landed_exposure and not any(kw in basis for kw in keywords):
            raise EngineError(
                "inner_visible_basis_missing",
                "inner_visible[%s] basis %r names no visibility "
                "condition (exposure/changing/witnessed) and this beat "
                "has no exposure landing" % (i, basis),
            )
        if isinstance(presence, list) and (viewer not in presence or owner not in presence):
            raise EngineError(
                "inner_visible_basis_missing",
                "inner_visible[%s] viewer/owner not both present this beat" % i,
            )
        entry = {
            "viewer": viewer, "owner": owner, "layer": layer,
            "basis": basis, "segment_id": str(current.get("segment_id")),
            "grain": finalized[0].get("grain") if finalized else None,
        }
        if entry not in today:
            today.append(entry)
    tx.write_json("weather.json", weather_doc)


def run_segment_beats(datadir, beats_path=None):
    """Certify the derivation layer and store the Q34 beat records.

    This is the fixed outlet of the directed stage. A solo segment
    certifies in one call: its participant must hold a derivation
    package (assemble) and a frozen beat (freeze) for every grain.

    A multi-participant segment certifies ONE grain per call, in
    grain order (V21): the call carries that grain's Q34 records
    only, every participant must hold a package and a frozen beat
    for that grain, and the records validate against the direction
    tier and the ledger currents frozen at the first certification.
    The stage advances to beaten only when every grain is
    certified, so no derivation for a later grain can be frozen
    before the earlier grains' adopted paths (the other
    participants' decided performance) exist.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    pipe_record = _pipeline_require(paths, seg_id, ("directed",), "segment beats")
    participants = [str(p) for p in current.get("participants") or []]
    grain_indexes = segment_grain_indexes(current)
    tx = Transaction(datadir)
    if (
        len(participants) >= 2
        and _effective_segment_class(paths, current, pipe_record) == "multi_daily"
    ):
        if beats_path is not None:
            raise EngineError(
                "invalid_beats",
                "beat records apply only to multi-escalated segments; "
                "segment %s is multi_daily" % seg_id,
            )
        missing_daily = _pipeline_freeze_coverage(paths, current)
        if missing_daily:
            raise EngineError(
                "pipeline_incomplete",
                "derivation layer incomplete for segment %s: %s"
                % (seg_id, "; ".join(missing_daily)),
            )
        _validate_frozen_basis_refs(paths, seg_id, participants)
        for _g in grain_indexes:
            _relay_grain_perceivable(tx, paths, seg_id, participants, _g,
                absent=presence_mod.absent_candidates(current) or [])
        _pipeline_advance(
            tx,
            paths,
            seg_id,
            pipe_record,
            "beaten",
            fields={"beats_certified": list(grain_indexes)},
        )
        hashes = tx.commit()
        return {
            "segment_id": seg_id,
            "stage": "beaten",
            "beats_stored": False,
            "segment_class": "multi_daily",
        }, hashes, None
    if len(participants) >= 2:
        if beats_path is None:
            raise EngineError(
                "beat_record_missing",
                "segment %s needs a Q34 beat-records file" % seg_id,
            )
        tier = adopted_tier_name(current.get("direction"))
        if tier is None:
            raise EngineError(
                "beat_record_invalid",
                "direction.adopted must be open, normal, or conservative",
            )
        certified = list((pipe_record or {}).get("beats_certified") or [])
        remaining = [g for g in grain_indexes if g not in certified]
        if not remaining:
            raise EngineError(
                "beat_not_sequential",
                "segment %s already has every grain certified" % seg_id,
            )
        next_grain = remaining[0]
        missing = _pipeline_freeze_coverage(
            paths, current, only_grains={next_grain}
        )
        if missing:
            raise EngineError(
                "pipeline_incomplete",
                "derivation layer incomplete for segment %s grain %s: %s"
                % (seg_id, next_grain, "; ".join(missing)),
            )
        _validate_frozen_basis_refs(
            paths, seg_id, participants, only_grains={next_grain}
        )
        beats = read_json(beats_path)
        records = require_list(beats, "beats file", code="beat_record_invalid")
        grains_in_file = {
            rec.get("grain") for rec in records if isinstance(rec, dict)
        }
        if len(records) != 1 or grains_in_file != {next_grain}:
            raise EngineError(
                "beat_not_sequential",
                "segment beats certifies one grain per call, in order; "
                "segment %s expects grain %s" % (seg_id, next_grain),
            )
        # Per-beat shame declaration gate (2026-12-17, D25-T6): this
        # grain's willingness/labels read the shame trajectory built
        # from earlier grains' events. An earlier certified grain
        # that landed escalated contact must already carry its shame
        # declaration — a filed event for that grain, or an explicit
        # shame_declared_through covering it — before this grain
        # certifies. Filing the events afterwards (bulk declaration) would
        # move the trajectory under records already adjudicated.
        if next_grain > 1:
            _stored_beats = read_json_optional(paths.beats(seg_id)) or []
            _landed_grains = set()
            for _rec in _stored_beats:
                if not isinstance(_rec, dict):
                    continue
                _g = _rec.get("grain")
                if type(_g) is not int or _g >= next_grain:
                    continue
                _escalated = (
                    _rec.get("s_rung") is not None
                    or _rec.get("z_rung") is not None
                    or (
                        isinstance(_rec.get("landed_extent"), (int, float))
                        and not isinstance(_rec.get("landed_extent"), bool)
                        and _rec["landed_extent"] > 0
                    )
                    or any(
                        isinstance(row, dict)
                        and type(row.get("b")) is int
                        and row["b"] >= 1
                        for row in (_rec.get("landed") or [])
                    )
                )
                if _escalated:
                    _landed_grains.add(_g)
            if _landed_grains:
                _declared_grains = {
                    e["grain"]
                    for e in _read_shame_events(paths, current)
                    if type(e.get("grain")) is int
                }
                _stim_doc = read_json_optional(
                    paths.work_stimulus(seg_id)
                ) or {}
                _through = _stim_doc.get("shame_declared_through")
                _missing = sorted(
                    g for g in _landed_grains
                    if g not in _declared_grains
                    and not (type(_through) is int and _through >= g)
                )
                if _missing:
                    raise EngineError(
                        "shame_declaration_missing",
                        "grain %s landed escalated contact but no shame "
                        "declaration is filed for it; file stimulus "
                        "shame_events (or shame_declared_through) for "
                        "grain %s before certifying grain %s"
                        % (_missing[0], _missing[0], next_grain),
                    )
        currents = _beat_validation_currents(paths, seg_id, participants)
        currents = _currents_with_shame_trajectory(
            paths, current, currents, through_grain=next_grain
        )
        # Q30(10) initiative gate: armed only here, at certification,
        # only for a multi_escalated segment with a screenable bystander.
        # Close and verify re-validate the stored record without it —
        # no retroactive requirement on already-certified segments.
        _absent = presence_mod.absent_candidates(current) or []
        _absent_n = len(_absent)
        require_initiative = (
            _effective_segment_class(paths, current, pipe_record) == "multi_escalated"
            and len(participants) - _absent_n >= 3
        )
        # Stand-down adjudication gate (2026-12-07): armed at the same
        # point as the initiative gate. A certified beat must carry an
        # adopted path or a stand_down record — the main actor's
        # inaction is an adjudication product, never a default. Close
        # and verify re-validate the stored record without it.
        require_adjudication = require_initiative
        # Mechanism-competition gate (2026-12-10): armed at the same
        # certification point, for every multi_escalated segment — a beat
        # with two or more paths must span at least two mechanism
        # families (path_mechanism_monopoly). Close and verify
        # re-validate stored records without it; stock records carry
        # no family labels and are never retroactively rejected.
        require_mechanism_diversity = (
            _effective_segment_class(paths, current, pipe_record) == "multi_escalated"
        )
        # Extent-descent floors (Q38(4)/Q40): the finalizer truncates
        # each adopted path's ladder at the main actor's effective
        # band − 20, read from the direction input pack's progression
        # section frozen for this segment.
        progression_bands = _progression_bands_for(paths, seg_id)
        # v1.87: presence declared at intent freeze is the beat's
        # presence filing when the beat record itself carries none;
        # conflicting declarations across participants are rejected.
        for _rec in beats:
            if isinstance(_rec, dict):
                if (current.get("basis") or {}).get("param_version") in ("2.1", "2.2"):
                    _comp = read_json_optional(
                        paths.compartment(seg_id, _protagonist_id(current) or config_mod.protagonist_id(paths.root))) or {}
                    for _fb in _comp.get("frozen_beats") or []:
                        if _fb.get("grain") == _rec.get("grain"):
                            _rec["observation_tags"] = list(
                                _fb.get("observation_tags") or [])
                _aggregate_presence(
                    paths, seg_id, participants, next_grain, _rec,
                    absent=presence_mod.absent_candidates(current) or [])
            if isinstance(_rec, dict) and _rec.get("presence") is None:
                _declared = []
                for _pid in participants:
                    _comp = read_json_optional(paths.compartment(seg_id, _pid)) or {}
                    for _fb in _comp.get("frozen_beats") or []:
                        if (
                            isinstance(_fb, dict)
                            and _fb.get("grain") == next_grain
                            and isinstance(_fb.get("presence"), dict)
                        ):
                            _declared.append(_fb["presence"])
                if _declared:
                    if any(d != _declared[0] for d in _declared[1:]):
                        raise EngineError(
                            "abc_presence_invalid",
                            "grain %s presence declarations disagree across "
                            "participants" % next_grain,
                        )
                    _rec["presence"] = copy.deepcopy(_declared[0])
        # v1.98: the beat record may not place an absent candidate
        # on scene — not in presence, not as an invitee, not in the
        # initiative screening, not in an actor group.
        for _rec in beats:
            if not isinstance(_rec, dict):
                continue
            if isinstance(_rec.get("presence"), dict):
                presence_mod.enforce_present_list(
                    current, _rec["presence"].get("present"),
                    "beat presence")
            for _inv in _rec.get("invitations") or []:
                if isinstance(_inv, dict):
                    presence_mod.enforce_not_absent(
                        current, _inv.get("seat"), "beat invitations")
            for _row in _rec.get("initiative_screening") or []:
                if isinstance(_row, dict):
                    presence_mod.enforce_not_absent(
                        current, _row.get("participant"),
                        "beat initiative_screening")
            for _grp in _rec.get("actor_groups") or []:
                if isinstance(_grp, dict):
                    presence_mod.enforce_not_absent(
                        current, _grp.get("actor"), "beat actor_groups")
        abc_ctx = _seed_contest_state(
            paths, seg_id, _abc_ctx(paths, current), next_grain)
        if abc_ctx is not None and len(
            ignition_mod.escalated_actor_set(current)) >= 2:
            # v1.95: co-present diced executors adjudicate through
            # actor_groups. Armed only at certification — close /
            # verify re-validate stored records without it, so stock
            # segments (D24-T3 form) are never retroactively refused.
            abc_ctx["require_actor_groups"] = True
        axes_ctx = _axes_ctx(paths, current)
        # Program-drawn PK (2026-12-10): the executor files scores,
        # premises and assignments only. The engine draws every duel
        # roll here, adjudicates adoption with its own draws, and the
        # finalized record — stamped pk_source="engine" — is what is
        # validated and stored. Filed pk rows are overwritten, never
        # read. The executor reads the stored record back before
        # writing step text.
        finalized = finalize_beat_records(
            beats, participants, tier, currents=currents,
            tendency_options=current.get("tendency_options"),
            segment_id=seg_id,
            progression_bands=progression_bands,
            abc_ctx=abc_ctx,
            axes_ctx=axes_ctx,
            absent=_absent,
        )
        # v1.88 ignition landing gate: an unignited pool segment
        # certifies no escalated landing; an ignited segment lands no
        # b above its entry's b_range. Legacy segments (no ignition
        # record) are untouched.
        _ign_records = ignition_mod.ignition_records(current)
        if _ign_records:
            _fired = ignition_mod.fired_records(current)
            _task = ignition_mod.task_record(current)
            _actor_rows = ignition_mod.fired_actor_rows(
                current, read_json_optional(paths.seeds) or {}
            )
            _ranges = ignition_mod.fired_entry_ranges(
                current, read_json_optional(paths.seeds) or {}
            )
            for _rec in finalized:
                _landed_rows = ignition_mod.landed_rows(_rec)
                _extent = _rec.get("landed_extent")
                if not _fired and _task is None:
                    if _rec.get("s_rung") is not None or _rec.get("z_rung") is not None:
                        raise EngineError(
                            "ignition_not_fired",
                            "segment %s did not ignite; grain %s s/z "
                            "landing is refused" % (seg_id, _rec.get("grain")),
                        )
                    if any(
                        isinstance(row.get("b"), int) and row["b"] > 0
                        for row in _landed_rows
                    ) or (
                        isinstance(_extent, (int, float))
                        and not isinstance(_extent, bool)
                        and _extent > 0
                    ):
                        raise EngineError(
                            "ignition_not_fired",
                            "segment %s did not ignite; grain %s escalated "
                            "landing (landed=%s, landed_extent=%s) is refused"
                            % (seg_id, _rec.get("grain"), _rec.get("landed"), _extent),
                        )
                else:
                    for _row in _landed_rows:
                        _b = _row.get("b")
                        if not isinstance(_b, int):
                            continue
                        _found = _actor_rows.get(str(_row.get("actor") or ""))
                        if _found is not None:
                            _rng = ignition_mod.row_b_range(_found[2])
                            if _rng is not None and _b > _rng[1]:
                                raise EngineError(
                                    "ignition_b_range_exceeded",
                                    "grain %s landed b=%s for %s above "
                                    "ignited row %s/%s b_range [%s, %s]"
                                    % (_rec.get("grain"), _b, _row.get("actor"),
                                       _found[0], _found[1], _rng[0], _rng[1]),
                                )
                        elif _fired:
                            for _pool_id, _entry_id, (_lo, _hi) in _ranges:
                                if _b > _hi:
                                    raise EngineError(
                                        "ignition_b_range_exceeded",
                                        "grain %s landed b=%s above ignited entry "
                                        "%s/%s b_range [%s, %s]"
                                        % (_rec.get("grain"), _b, _pool_id, _entry_id, _lo, _hi),
                                    )
        validate_beat_records(
            finalized, participants, tier, [next_grain], currents=currents,
            tendency_options=current.get("tendency_options"),
            require_initiative=require_initiative,
            require_adjudication=require_adjudication,
            segment_id=seg_id,
            require_mechanism_diversity=require_mechanism_diversity,
            abc_ctx=abc_ctx,
            axes_ctx=axes_ctx,
            require_premise_clean=True,
            absent=_absent,
        )
        _validate_inner_visible(paths, current, finalized, tx)
        _relay_grain_perceivable(tx, paths, seg_id, participants, next_grain,
            absent=presence_mod.absent_candidates(current) or [])
        stored = read_json_optional(paths.beats(seg_id)) or []
        merged = [
            rec
            for rec in stored
            if not (isinstance(rec, dict) and rec.get("grain") == next_grain)
        ] + finalized
        merged.sort(
            key=lambda rec: rec.get("grain") if isinstance(rec, dict) else 0
        )
        tx.write_json(relpath("work", seg_id, "beats.json"), merged)
        tx.write_json(relpath("work", seg_id, "beats_currents.json"), currents)
        _pipeline_certify_beat(
            tx, paths, seg_id, pipe_record, next_grain, grain_indexes
        )
        hashes = tx.commit()
        done = all(g in certified + [next_grain] for g in grain_indexes)
        return {
            "segment_id": seg_id,
            "stage": "beaten" if done else "directed",
            "grain": next_grain,
            "beats_stored": True,
            "pk_source": "engine",
            "adopted_path_id": finalized[0].get("adopted_path_id"),
            "abc_a": finalized[0].get("abc_a"),
            "landed": finalized[0].get("landed"),
            "s_rung": finalized[0].get("s_rung"),
            "z_rung": finalized[0].get("z_rung"),
            "wake_roll": finalized[0].get("wake_roll"),
            "woke_at_beat": finalized[0].get("woke_at_beat"),
        }, hashes, None
    if beats_path is not None:
        raise EngineError(
            "invalid_beats",
            "beat records apply only to multi-participant segments",
        )
    missing = _pipeline_freeze_coverage(paths, current)
    if missing:
        raise EngineError(
            "pipeline_incomplete",
            "derivation layer incomplete for segment %s: %s"
            % (seg_id, "; ".join(missing)),
        )
    _validate_frozen_basis_refs(paths, seg_id, participants)
    for _g in grain_indexes:
        _relay_grain_perceivable(tx, paths, seg_id, participants, _g,
                absent=presence_mod.absent_candidates(current) or [])
    _pipeline_advance(
        tx,
        paths,
        seg_id,
        pipe_record,
        "beaten",
        fields={"beats_certified": list(grain_indexes)},
    )
    hashes = tx.commit()
    return {
        "segment_id": seg_id,
        "stage": "beaten",
        "beats_stored": False,
    }, hashes, None


def run_segment_script(datadir, steps_path):
    """Install the open segment's steps: the pipeline's only door for
    steps. The steps are written from the frozen beats, so this runs
    only after segment beats has certified the derivation layer. A
    filed stimulus document must carry a passing compute, so a
    physiology-dependent landing is computed before it is scripted,
    never after."""
    paths = Paths(datadir)
    _require_datadir(paths)
    current = _load_current(paths)
    seg_id = str(current["segment_id"])
    pipe_record = _pipeline_require(paths, seg_id, ("beaten",), "segment script")
    payload = read_json(steps_path)
    require_object(payload, "script file", code="invalid_segment")
    require_keys(payload, ("steps",), "script file", code="invalid_segment")
    steps = payload["steps"]
    validate_steps_complete(steps)
    presence_mod.enforce_step_text(paths, current, steps)
    validate_step_state_tags(steps, current.get("direction"))
    # v1.97 clothing_leak (script): a step that names a participant's
    # inner-layer item together with a non-owner participant asserts
    # that person's perception of it; refused unless the layer has
    # turned visible to them today.
    _world_clothing = read_json_optional(paths.world) or {}
    _weather_doc = clothing_mod.load_weather(paths.root)
    _date_str = _clothing_date(paths, current)
    _participants = [str(x) for x in (current.get("participants") or [])]
    for _step in steps:
        _text = json.dumps(_step, ensure_ascii=False)
        for _pid in _participants:
            _layers = _clothing_world_layers(_world_clothing, _pid)
            if not _layers:
                continue
            for _layer, _name in clothing_mod.inner_item_names(_layers).items():
                if not _name or _name not in _text:
                    continue
                for _viewer in _participants:
                    if _viewer == _pid or _viewer not in _text:
                        continue
                    _visible = clothing_mod.visibility_for(
                        _weather_doc, _date_str, _viewer, _pid
                    )
                    if _layer not in _visible:
                        raise EngineError(
                            "clothing_leak",
                            "step names %s's %s item %r together with %s, "
                            "to whom it is not visible today"
                            % (_pid, _layer, _name, _viewer),
                        )
    if paths.work_stimulus(seg_id).is_file():
        compute = read_json_optional(paths.work_compute(seg_id)) or {}
        phenomena = compute.get("phenomena") or []
        _stim_facts, stim_claims = _read_stimulus_doc(
            paths, current, _all_characters(paths)
        )
        if phenomena or any(
            claim.get("kind") == "phenomena_ack" for claim in stim_claims
        ):
            # Phenomena gate (user ruling 2026-12-02): steps may only
            # be installed once every computed sleep phenomenon is
            # acknowledged by a phenomena_ack claim in the stimulus
            # filing — the steps are where the phenomenon must be
            # presented, so the acknowledgement binds here first and
            # is reconciled again at close.
            check_phenomena_acks(stim_claims, phenomena)
        if compute.get("passed") is not True:
            raise EngineError(
                "stimulus_not_passed",
                "segment %s has a stimulus filing whose compute has not "
                "passed; fix the stimulus or the claimed landings first"
                % seg_id,
            )
    current["steps"] = copy.deepcopy(steps)
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    _pipeline_advance(tx, paths, seg_id, pipe_record, "scripted", drop=("rewalk",))
    hashes = tx.commit()
    return {
        "segment_id": seg_id,
        "stage": "scripted",
        "steps": len(steps),
    }, hashes, None


def run_roll(datadir, character_id, odds_path):
    paths = Paths(datadir)
    current = _load_current(paths)
    seg_id = current["segment_id"]
    _require_participant(current, character_id)
    _require_direction_set(current)

    odds = read_json(odds_path)
    validate_odds(odds)
    roll_value, outcome = _weighted_pick(odds["options"], odds["weights"])
    record = {
        "character": str(character_id),
        "options": copy.deepcopy(odds["options"]),
        "weights": copy.deepcopy(odds["weights"]),
        "basis": copy.deepcopy(odds["basis"]),
        "roll": roll_value,
        "outcome": outcome,
    }

    if not isinstance(current.get("basis"), dict):
        current["basis"] = {}
    current["basis"].setdefault("rolls", []).append(copy.deepcopy(record))

    work_basis = read_json_optional(paths.work_basis(seg_id)) or {}
    work_basis.setdefault("rolls", []).append(copy.deepcopy(record))

    _guard_basis(current.get("basis"), work_basis, segment=current)
    tx = Transaction(datadir)
    tx.write_json("segment_current.json", current)
    tx.write_json(relpath("work", seg_id, "basis.json"), work_basis)
    hashes = tx.commit()
    return {"outcome": outcome, "roll": roll_value, "character_id": str(character_id)}, hashes, record



def _beat_axis_landings(paths, seg_id):
    """S/Z landings from certified beats.

    Returns (axis_s_landings, axis_z_landings, woke_at_beat, z_actors):
    axis_z_landings holds only pre-wake z_rung landings (the waking
    beat and anything after it never ratchet the sleep track).
    """
    beats = read_json_optional(paths.beats(seg_id))
    axis_s_landings = {}
    axis_z_landings = {}
    z_actors = set()
    woke = None
    if not isinstance(beats, list):
        return axis_s_landings, axis_z_landings, woke, z_actors
    for beat in sorted(
        (b for b in beats if isinstance(b, dict)),
        key=lambda b: b.get("grain") or 0,
    ):
        s_raw = beat.get("s_rung")
        s_rows = s_raw if isinstance(s_raw, list) else [s_raw]
        for s_rung in s_rows:
            if isinstance(s_rung, dict) and s_rung.get("actor"):
                axis_s_landings.setdefault(str(s_rung["actor"]), []).append(
                    s_rung.get("rung")
                )
        z_rung = beat.get("z_rung")
        if isinstance(z_rung, dict) and z_rung.get("actor"):
            z_actors.add(str(z_rung["actor"]))
            if woke is None and beat.get("woke_at_beat") is None:
                axis_z_landings.setdefault(str(z_rung["actor"]), []).append(
                    z_rung.get("rung")
                )
        if beat.get("woke_at_beat") is not None and woke is None:
            woke = beat["woke_at_beat"]
    return axis_s_landings, axis_z_landings, woke, z_actors


def _axes_close_derivation(paths, current):
    """Program-derived S/Z close record, or None for a legacy
    segment with no s/z landings and no fired sleep/pool pool."""
    seg_id = str(current["segment_id"])
    axis_s_landings, axis_z_landings, woke, z_actors = _beat_axis_landings(paths, seg_id)
    fired_pools = [
        str(record.get("pool")) for record in ignition_mod.fired_records(current)
    ]
    if not axis_s_landings and not axis_z_landings and woke is None and not z_actors:
        return None
    return {
        "axis_s_landings": axis_s_landings,
        "axis_z_landings": axis_z_landings,
        "woke_at_beat": woke,
        "axis_z_actors": sorted(z_actors),
        "fired_pools": fired_pools,
    }


def _abc_close_derivation(paths, current, closing):
    """Program-derived close facts for an ABC segment (v1.87).

    Returns None for a legacy segment (no landed coordinates).
    Otherwise: booking tiers derived from landed tags (filed
    coerced_* facts must match the derivation exactly — the executor
    no longer self-selects tiers), plan reconciliation against
    direction next_step_targets coordinates, and insider conversions
    (deep-contact landed contact, perceived; never-insider ids excluded).
    Raises before any close write on a booking mismatch.
    """
    seg_id = str(current["segment_id"])
    landed_by_actor = _abc_landed_by_actor(paths, seg_id)
    if not landed_by_actor:
        return None
    table, _sha = abc_mod.load_table(paths.root)
    if table is None:
        return None
    facts, _claims = _load_open_fact_doc(paths, current, _all_characters(paths))
    filed = {}
    complete_actors = set()
    for fact in facts:
        ftype = fact.get("type")
        if ftype in ("coerced_touch", "coerced_deep", "coerced_complete"):
            actor = fact.get("to") or fact.get("actor")
            if actor:
                filed.setdefault(str(actor), set()).add(ftype)
                if ftype == "coerced_complete":
                    complete_actors.add(str(actor))
    declared = closing.get("abc_complete_actors")
    if isinstance(declared, list):
        complete_actors.update(str(a) for a in declared)
    light_actors = {
        actor for actor, coords in landed_by_actor.items()
        if any(coord.get("light") for coord in coords)
    }
    # Light seats have no pairs/achieved stock: their coerced tier
    # is recorded in-segment only, never booked to an account
    # (promotion below converts it to the starting obedience).
    bookable = {
        actor: coords for actor, coords in landed_by_actor.items()
        if actor not in light_actors
    }
    derived = abc_mod.booking_tiers(table, bookable, complete_actors)
    for actor in sorted(set(derived) | set(filed)):
        want = set(derived.get(actor) or [])
        got = filed.get(actor) or set()
        if want != got:
            raise EngineError(
                "abc_booking_mismatch",
                "coerced booking for %s filed %s does not match the "
                "tiers derived from landed coordinates %s"
                % (actor, sorted(got), sorted(want)),
            )
    # Plan reconciliation: landed >= target coordinate (same A).
    reconciliation = []
    direction = current.get("direction") or {}
    for row in direction.get("next_step_targets") or []:
        if not isinstance(row, dict) or not isinstance(row.get("target"), dict):
            continue
        actor = str(row.get("actor"))
        target = abc_mod.validate_coordinate(
            table, row["target"], "next_step_targets.target"
        )
        realized = any(
            abc_mod.coord_geq(table, coord, target)
            for coord in landed_by_actor.get(actor) or []
        )
        reconciliation.append(
            {
                "actor": actor,
                "outlook_ref": row.get("outlook_ref"),
                "target": target,
                "realized": realized,
                "landed": landed_by_actor.get(actor) or [],
            }
        )
    # Insider conversion at segment end: deep-contact landed
    # contact the protagonist perceived. Perception evidence: a shame event or
    # stimulus fact for the actor without perceived=false; sleep /
    # unconscious segments declare perceived=false and never convert.
    shame_events = _read_shame_events(paths, current)
    unperceived_actors = {
        str(e.get("actor"))
        for e in shame_events
        if e.get("perceived") is False
    }
    insiders_now = abc_mod.load_insiders(paths.root)
    # An actor whose landings are dormant-track landings earns no
    # insider conversion — they were not perceived.
    _s_l, _z_l, _woke, axis_z_actors = _beat_axis_landings(paths, seg_id)
    _cfg = config_mod.load_config(paths.root)
    _never_insider = {str(x) for x in _cfg.get("never_insider") or []}
    _internal = {str(x) for x in _cfg.get("internal_channels") or []}
    conversions = []
    for actor, coords in sorted(landed_by_actor.items()):
        if actor in light_actors:
            continue
        if actor in insiders_now or actor in _never_insider:
            continue
        if actor in unperceived_actors:
            continue
        if actor in axis_z_actors:
            continue
        for coord in coords:
            rung = abc_mod.rung_of(table, coord["a"], coord["b"], coord["c"])
            internal_touch = (
                rung is not None
                and rung["tags"]["contact"] == "touch"
                and coord["b"] >= 3
                and any(ch in _internal for ch in rung["tags"]["channels"])
            )
            if rung is not None and (
                rung["tags"]["contact"] == "deep" or internal_touch
            ):
                conversions.append(actor)
                break
    # Light promotion: a light seat crossing the insider line
    # (perceived, per config.promotion_rules) is
    # filed into a character at segment end — identity from the
    # scene role, insider registry, achieved coordinate from the
    # landing, obedience starting at this segment's highest coerced
    # tier. Cloth-only contact dissipates unfiled.
    promotions = []
    filed_promotions = {}
    for row in closing.get("light_promotions") or []:
        if isinstance(row, dict) and row.get("seat"):
            filed_promotions[str(row["seat"])] = row
    for seat in sorted(light_actors):
        coords = landed_by_actor[seat]
        crossing = []
        for coord in coords:
            rung = abc_mod.rung_of(table, coord["a"], coord["b"], coord["c"])
            if rung is None:
                continue
            tags = rung["tags"]
            internal = any(ch in _internal for ch in tags.get("channels") or [])
            for rule in _cfg.get("promotion_rules") or []:
                if not isinstance(rule, dict):
                    continue
                if rule.get("a") and coord["a"] != rule["a"]:
                    continue
                b_rule = rule.get("b")
                if isinstance(b_rule, list) and coord["b"] not in b_rule:
                    continue
                if isinstance(b_rule, int) and coord["b"] != b_rule:
                    continue
                if coord["c"] < int(rule.get("min_c") or 0):
                    continue
                contact = rule.get("contact")
                if contact and tags.get("contact") not in (contact if isinstance(contact,list) else [contact]):
                    continue
                if rule.get("requires_internal_channel") and not internal:
                    continue
                crossing.append(coord)
                break
        if not crossing:
            continue
        if seat in unperceived_actors or seat in axis_z_actors:
            continue
        row = filed_promotions.get(seat)
        if row is None:
            raise EngineError(
                "light_promotion_missing",
                "light seat %s crossed the insider line %s; closing "
                "must file light_promotions [{seat, character_id, "
                "identity}] to file the actor into a character"
                % (seat, crossing),
            )
        character_id = row.get("character_id")
        identity = row.get("identity")
        if not isinstance(character_id, str) or not character_id.strip() \
                or not isinstance(identity, str) or not identity.strip():
            raise EngineError(
                "light_promotion_invalid",
                "light_promotions for %s needs character_id and "
                "identity (scene role)" % seat,
            )
        if (paths.root / "characters" / ("%s.json" % character_id)).is_file():
            raise EngineError(
                "light_promotion_invalid",
                "character_id %s already has a character file"
                % character_id,
            )
        tiers = abc_mod.booking_tiers(
            table, {seat: coords}, complete_actors
        ).get(seat) or []
        tier_value = max(
            (COERCED_TIER_VALUES.get(t, 0) for t in tiers), default=0
        )
        best = max(crossing, key=lambda c: (c["b"], c["c"]))
        promotions.append({
            "seat": seat,
            "character_id": character_id,
            "identity": identity,
            "coordinate": {"a": best["a"], "b": best["b"], "c": best["c"]},
            "obedience_start": tier_value,
        })
    return {
        "landed_by_actor": landed_by_actor,
        "booking_tiers": {k: sorted(v) for k, v in derived.items()},
        "plan_reconciliation": reconciliation,
        "insider_conversions": conversions,
        "light_promotions": promotions,
    }



def _task_prior_booked(paths, task_id):
    """{actor: highest coerced tier value already booked} across
    archived segments of the same task (v1.91 supplement base)."""
    booked = {}
    archive_dir = paths.archive
    if not archive_dir.is_dir():
        return booked
    for path in sorted(archive_dir.glob("segment_*.json")):
        doc = read_json_optional(path)
        if not isinstance(doc, dict):
            continue
        outcome = doc.get("task_outcome")
        if not isinstance(outcome, dict) or outcome.get("task_id") != task_id:
            continue
        for actor, value in (outcome.get("booked_tiers") or {}).items():
            if isinstance(value, int) and value > booked.get(str(actor), 0):
                booked[str(actor)] = value
    return booked


def _apply_task_supplement(paths, current, facts):
    """Convert filed coerced tiers into cross-segment increments.

    Within one user_task event the same actor books the event's
    highest tier in total: a later segment reaching a higher tier
    books only the difference (coerced_supplement), reaching no
    higher books nothing. Non-task segments pass through.
    """
    task = ignition_mod.task_record(current)
    if task is None:
        return facts
    prior = _task_prior_booked(paths, task["task_id"])
    if not prior:
        return facts
    out = []
    for fact in facts:
        ftype = fact.get("type")
        if ftype in COERCED_TIER_VALUES:
            actor = str(fact.get("to") or "")
            value = COERCED_TIER_VALUES[ftype]
            already = prior.get(actor, 0)
            if already >= value:
                continue
            if already > 0:
                converted = dict(fact)
                converted["type"] = "coerced_supplement"
                converted["grade"] = value - already
                converted["supplement_of"] = ftype
                out.append(converted)
                continue
        out.append(fact)
    return out


def _task_outcome(paths, current, closing, abc_close):
    """Close-time judgment of a user_task segment (v1.91).

    The event's highest landed coordinate judges the target:
    coordinate / behavior_class -> achieved | partial |
    not_achieved; open -> reported with the actual highest
    coordinate. booked_tiers carries each actor's event-total
    coerced tier value after this segment (supplement base for
    later segments). An unachieved, uncancelled, unexpired task
    stays open and rides world.unresolved.
    """
    task = ignition_mod.task_record(current)
    if task is None:
        return None
    seg_id = str(current["segment_id"])
    landed_by_actor = _abc_landed_by_actor(paths, seg_id)
    table, _sha = abc_mod.load_table(paths.root)
    all_coords = []
    highest_by_actor = {}
    for actor, coords in landed_by_actor.items():
        for coord in coords:
            row = {"actor": actor, "a": coord["a"], "b": coord["b"], "c": coord["c"]}
            all_coords.append(row)
            best = highest_by_actor.get(actor)
            if best is None or (coord["b"], coord["c"]) > (best["b"], best["c"]):
                highest_by_actor[actor] = row
    highest = None
    for row in all_coords:
        if highest is None or (row["b"], row["c"]) > (highest["b"], highest["c"]):
            highest = row
    target = task.get("target") or {}
    kind = target.get("kind")
    if kind == "coordinate" and table is not None:
        if any(abc_mod.coord_geq(table, row, target) for row in all_coords):
            outcome = "achieved"
        elif any(row["b"] >= 1 for row in all_coords):
            outcome = "partial"
        else:
            outcome = "not_achieved"
    elif kind == "behavior_class" and table is not None:
        classes = set()
        for row in all_coords:
            cell = abc_mod.cell_of(table, row["a"], row["b"])
            if cell:
                classes.add(cell["class"])
        if target.get("class") in classes:
            outcome = "achieved"
        elif any(row["b"] >= 1 for row in all_coords):
            outcome = "partial"
        else:
            outcome = "not_achieved"
    else:
        outcome = "reported"
    prior = _task_prior_booked(paths, task["task_id"])
    derived = (abc_close or {}).get("booking_tiers") or {}
    booked = dict(prior)
    supplement = {}
    for actor, tiers in derived.items():
        value = max((COERCED_TIER_VALUES.get(tier, 0) for tier in tiers), default=0)
        if value > booked.get(actor, 0):
            if booked.get(actor, 0) > 0:
                supplement[actor] = value - booked[actor]
            booked[actor] = value
    declared_status = closing.get("task_status")
    deadline = task.get("deadline")
    expired = False
    if deadline:
        end_dt = parse_iso8601(current.get("end"))
        deadline_dt = parse_iso8601(deadline)
        expired = bool(end_dt and deadline_dt and end_dt >= deadline_dt)
    if declared_status == "cancelled":
        status = "cancelled"
    elif declared_status == "open":
        status = "open"
    elif declared_status == "closed" or outcome in ("achieved", "reported"):
        status = "closed"
    elif expired:
        status = "expired"
    else:
        status = "open"
    return {
        "task_id": task["task_id"],
        "source_ref": task.get("source_ref"),
        "actors": ignition_mod.task_actors(current),
        "target": copy.deepcopy(target),
        "outcome": outcome,
        "status": status,
        "highest_landed": highest,
        "highest_by_actor": highest_by_actor,
        "booked_tiers": booked,
        "supplement": supplement,
        "deadline": deadline,
    }



def _clothing_armed_start(paths, current, pid, world=None):
    basis = current.get("basis") if isinstance(current.get("basis"), dict) else {}
    start = (basis.get("clothing_start") or {}).get(pid)
    if isinstance(start, dict):
        return start
    if world is None:
        world = read_json_optional(paths.world) or {}
    return _clothing_world_layers(world, pid)


def _reconcile_clothing_close(paths, current, closing_parts):
    """v1.97 close reconciliation for armed participants.

    End layers = segment-start layers plus declared clothing_change
    rows (validated, Q6 invariant).  A submitted clothing_layers
    must equal the reconciled end; a submitted clothing text must
    equal the program-derived text (omitted text is filled from the
    derivation).  Exposure landings (uncovering rungs) require
    either a clothing_change carrying the un-restored state or an
    explicit clothing_restored=true assertion — never a silent
    default restoration.  Returns {pid: end_layers}.
    """
    world = read_json_optional(paths.world) or {}
    participants = [str(x) for x in (current.get("participants") or [])]
    end_layers = {}
    exposure = False
    beats = read_json_optional(paths.beats(str(current.get("segment_id")))) or []
    table, _sha = abc_mod.load_table(paths.root)
    if table is not None:
        for rec in beats:
            if not isinstance(rec, dict):
                continue
            for row in ignition_mod.landed_rows(rec):
                if not isinstance(row, dict):
                    continue
                cell = abc_mod.cell_of(table, row.get("a"), row.get("b"))
                if not cell:
                    continue
                for rung in cell.get("rungs") or []:
                    if rung.get("c") == row.get("c") and any(
                        kw in (rung.get("name") or "")
                        for kw in ("removed top", "uncovered", "moved clothing")
                    ):
                        exposure = True
    _absent = set(presence_mod.absent_candidates(current) or [])
    for pid in participants:
        if pid in _absent:
            continue
        start = _clothing_armed_start(paths, current, pid, world=world)
        if start is None:
            continue
        entry = closing_parts.get(pid) or {}
        changes = entry.get("clothing_change")
        end = clothing_mod.apply_clothing_change(
            start, changes, what="closing.participants.%s.clothing_change" % pid
        )
        submitted_layers = entry.get("clothing_layers")
        if submitted_layers is not None:
            clothing_mod.validate_layers(
                submitted_layers,
                what="closing.participants.%s.clothing_layers" % pid,
            )
            if submitted_layers != end:
                raise EngineError(
                    "clothing_layers_mismatch",
                    "%s submitted clothing_layers do not equal segment-start "
                    "layers plus declared clothing_change" % pid,
                )
        derived = clothing_mod.derive_clothing_text(end)
        submitted_text = entry.get("clothing")
        if submitted_text is not None and submitted_text != derived:
            raise EngineError(
                "clothing_text_mismatch",
                "%s clothing text %r is not the program-derived %r; "
                "omit the cell or copy the derivation (clothing show)"
                % (pid, submitted_text, derived),
            )
        entry["clothing"] = derived
        entry["clothing_layers"] = copy.deepcopy(end)
        if pid == config_mod.protagonist_id(paths.root) and exposure and not changes:
            if entry.get("clothing_restored") is not True:
                raise EngineError(
                    "clothing_restoration_undeclared",
                    "exposure landing (uncovering) this segment: declare "
                    "clothing_change carrying the un-restored state, or "
                    "clothing_restored=true if restored before segment end",
                )
        end_layers[pid] = end
    return end_layers


def run_segment_close(datadir, closing_path, advance=False):
    paths = Paths(datadir)
    _require_datadir(paths)
    require_timeline_advancing(paths)
    current = _load_current(paths)
    # Same check as set-direction. Close is the backstop for a segment
    # whose direction was already stored before the executors were named.
    _enforce_seed_executor_gate(current, paths)
    # C12A backstop: a direction record that carries based_on_inputs
    # must still match the work pack. Pre-C12A segments have no such
    # field and skip this gate.
    direction_inputs_pack = _direction_inputs_for_close(current, paths)
    # A direction that already carries C12B fields is checked again.
    # A direction stored at open, with none of those keys, skips this.
    if direction_has_c12b_fields(current.get("direction")):
        _enforce_c12b_gate(current, paths, current.get("direction"))
    # Existence-proof backstop, same shape as C12B: a stored direction
    # carrying any proof key is revalidated in full; one with none
    # predates the gate and skips this.
    if direction_has_proof_fields(current.get("direction")):
        validate_direction_proof(current.get("direction"), required=False)
    seg_id = current["segment_id"]
    participants = [str(p) for p in current["participants"]]
    pipe_record = _pipeline_require(
        paths, seg_id, ("scripted",), "segment close"
    )

    validate_steps_complete(current.get("steps"))

    closing = read_json(closing_path)
    require_object(closing, "closing", code="invalid_closing")
    require_keys(
        closing,
        ("participants", "segment_end_sync", "verification"),
        "closing",
        code="invalid_closing",
    )
    closing_parts = require_object(closing["participants"], "closing.participants", code="invalid_closing")
    require_object(closing["segment_end_sync"], "segment_end_sync", code="invalid_closing")
    verification = require_object(closing["verification"], "verification", code="invalid_closing")

    # v1.98: absent candidates book nothing — no closing entry, no
    # derivation, no participant_states change; their world state
    # carries over untouched.
    absent = set(presence_mod.absent_candidates(current) or [])
    for pid in sorted(absent):
        if pid in closing_parts:
            presence_mod.enforce_not_absent(
                current, pid, "closing.participants")
    present_participants = [p for p in participants if p not in absent]

    for pid in present_participants:
        if pid not in closing_parts:
            raise EngineError("invalid_closing", "missing participant %s" % pid)
        st = require_object(closing_parts[pid], "closing.participants.%s" % pid, code="invalid_closing")
        for part in STATE_PARTS:
            if part not in st:
                # v1.97: armed participants may omit the clothing
                # text cell; the engine derives it from layers.
                if part == "clothing" and _clothing_armed_start(paths, current, pid):
                    continue
                raise EngineError("invalid_closing", "missing %s for %s" % (part, pid))
            nonempty_text(st[part], "%s for %s" % (part, pid), code="invalid_closing")
        if "memory" not in st:
            raise EngineError("invalid_closing", "missing memory for %s" % pid)
        mem = require_list(st["memory"], "memory for %s" % pid, code="invalid_closing")
        for i, entry in enumerate(mem):
            require_keys(entry, ("time", "text"), "memory[%s] for %s" % (i, pid), code="invalid_closing")
            nonempty_text(entry["time"], "memory[%s].time for %s" % (i, pid), code="invalid_closing")
            nonempty_text(entry["text"], "memory[%s].text for %s" % (i, pid), code="invalid_closing")

    extra = [k for k in closing_parts if k not in participants]
    if extra:
        raise EngineError("invalid_closing", "unknown participants: %s" % ", ".join(extra))
    clothing_end = _reconcile_clothing_close(paths, current, closing_parts)

    close_warnings = _enforce_derivation_writeback(
        paths, current, closing_parts
    ) or []
    _enforce_experience_gist(paths, current, closing_parts)
    # Segment-level next_step reconciliation (2026-12-16): the
    # all-actor review lives here, not in any actor's derivation.
    _review = closing.get("next_step_review")
    if _review is not None:
        require_list(_review, "closing.next_step_review", code="invalid_closing")
        for _i, _row in enumerate(_review):
            require_object(
                _row, "next_step_review[%s]" % _i, code="invalid_closing"
            )
            presence_mod.enforce_not_absent(
                current, _row.get("actor"), "closing.next_step_review")
            if str(_row.get("actor")) not in participants:
                raise EngineError(
                    "invalid_closing",
                    "next_step_review[%s].actor is not a participant" % _i,
                )
            if not isinstance(_row.get("realized"), bool):
                raise EngineError(
                    "invalid_closing",
                    "next_step_review[%s].realized must be boolean" % _i,
                )
            nonempty_text(
                _row.get("note"),
                "next_step_review[%s].note" % _i,
                code="invalid_closing",
            )

    if pipe_record is not None:
        actual_grains = len(current.get("grains") or [])
        if actual_grains != 5:
            raise EngineError(
                "invalid_closing",
                "segment %s holds %s grains; the pipeline requires "
                "exactly 5" % (seg_id, actual_grains),
            )
        if verification.get("grains_executed") != actual_grains:
            raise EngineError(
                "invalid_closing",
                "verification.grains_executed must be %s (counted "
                "from the segment's grains)" % actual_grains,
            )
    elif verification.get("grains_executed") != 5:
        raise EngineError(
            "invalid_closing",
            "verification.grains_executed must be 5",
        )
    pkg_count = _package_count(paths, seg_id)
    if verification.get("packages_checked") != pkg_count:
        raise EngineError(
            "invalid_closing",
            "verification.packages_checked must be %s" % pkg_count,
        )

    validate_step_state_tags(current.get("steps"), current.get("direction"))
    if "excitement_satiety" in closing:
        validate_excitement_satiety(closing.get("excitement_satiety"))
    validate_closing_time_budget(closing, current)

    basis = current.get("basis") if isinstance(current.get("basis"), dict) else {}
    validate_goal_attempts(basis.get("open_goals"), closing.get("goal_attempts"))
    _enforce_constraint_outcome(paths, current, closing)
    beats = _beats_for_close(paths, current)
    # Perceived skeleton (2026-12-18): escalated segments must declare
    # the structured perceived skeleton; the engine renders prose.
    _skel_required = (
        _effective_segment_class(paths, current, pipe_record) == "multi_escalated"
    )
    perceived_skeleton = skeleton_mod.validate_skeleton(
        closing.get("perceived_skeleton"), current, beats,
        skeleton_mod.character_names(paths.root), required=_skel_required,
    )
    perceived_prose = (
        skeleton_mod.render_skeleton(perceived_skeleton)
        if perceived_skeleton else None
    )
    abc_close = _abc_close_derivation(paths, current, closing)
    axes_close = _axes_close_derivation(paths, current)
    task_outcome = _task_outcome(paths, current, closing, abc_close)
    appointments_doc = _appointments_for_close(paths, closing, current)

    world = read_json(paths.world)
    day = read_json(paths.day)
    characters = {pid: read_json(paths.character(pid)) for pid in participants}

    new_version = int(world.get("version") or 0) + 1
    world["version"] = new_version
    world["world_time"] = current.get("end")
    world["last_settled_time"] = current.get("end")
    world["current_segment_id"] = None
    if not isinstance(world.get("characters"), dict):
        world["characters"] = {}
    for pid in present_participants:
        st = closing_parts[pid]
        world["characters"][pid] = {part: st[part] for part in STATE_PARTS}
        if pid in clothing_end:
            world["characters"][pid]["clothing_layers"] = copy.deepcopy(
                clothing_end[pid]
            )
    if "unresolved" in closing:
        require_list(closing["unresolved"], "unresolved", code="invalid_closing")
        world["unresolved"] = copy.deepcopy(closing["unresolved"])
    if task_outcome is not None and task_outcome["status"] == "open":
        unresolved = world.get("unresolved")
        if not isinstance(unresolved, list):
            unresolved = []
            world["unresolved"] = unresolved
        if not any(
            isinstance(item, dict) and item.get("task_id") == task_outcome["task_id"]
            for item in unresolved
        ):
            unresolved.append(
                {
                    "task_id": task_outcome["task_id"],
                    "kind": "user_task",
                    "outcome": task_outcome["outcome"],
                    "target": copy.deepcopy(task_outcome["target"]),
                    "deadline": task_outcome["deadline"],
                }
            )

    # v1.80: closing memory entries land in the record store (typed,
    # keyed, indexed), never in the character file. The counterpart
    # key is the segment's other principal: for a supporting character
    # in a segment with the protagonist, that is the protagonist.
    new_records = []
    experience_gists = {}
    for cid in _fact_named_actor_ids(paths, current):
        entry = closing_parts.get(cid)
        if isinstance(entry, dict) and isinstance(entry.get("experience_gist"), str):
            experience_gists[cid] = entry["experience_gist"]
    _protagonist = _protagonist_id(current) or config_mod.protagonist_id(paths.root)
    for pid in present_participants:
        for entry in closing_parts[pid]["memory"]:
            text = entry["text"]
            if pid != _protagonist and _protagonist in participants:
                counterpart = _protagonist
            elif pid == _protagonist and len(participants) == 2:
                counterpart = next(p for p in participants if p != pid)
            else:
                counterpart = None
            record = {
                "character": pid,
                "type": "outlook" if text.startswith("[plan") else "experience",
                "counterpart": counterpart,
                "date": entry["time"],
                "segment_id": seg_id,
                "status": "active",
                "text": text,
                "perception": "experienced" if pid == _protagonist else None,
            }
            if record["type"] == "experience" and pid in experience_gists:
                record["gist"] = experience_gists[pid]
            new_records.append(record)

    # Outlook writeback (2026-12-10, re-homed 2026-12-11): a fact-named
    # participant's derivation outlook is appended to the actor's record store
    # as an outlook record and the actor's state_psych cell replaces the actor's
    # psych_state — the same writeback position as the progression
    # booking — so the actor's next derivation package carries both through
    # the seats. The psych summary cell is archived only and never
    # written back. A pre-listed seat the facts never cast receives
    # neither: a seat is not an experience.
    character_writebacks, outlook_records = _apply_character_writebacks(
        paths, current, closing_parts, characters
    )
    new_records.extend(outlook_records)

    closed_idx = None
    for i, seg in enumerate(day.get("segments") or []):
        if seg.get("id") == seg_id:
            seg["status"] = "elapsed"
            closed_idx = i
    if advance and closed_idx is not None:
        for seg in day["segments"][closed_idx + 1 :]:
            if seg.get("status") == "pending":
                seg["status"] = "current"
                break
    day["version"] = int(day.get("version") or 0) + 1

    archived = copy.deepcopy(current)
    archived["status"] = "elapsed"
    archived["segment_end_sync"] = copy.deepcopy(closing["segment_end_sync"])
    archived["verification"] = copy.deepcopy(verification)
    archived["world_version"] = new_version
    if direction_inputs_pack is not None:
        if not isinstance(archived.get("basis"), dict):
            archived["basis"] = {}
        archived["basis"]["direction_inputs"] = copy.deepcopy(direction_inputs_pack)
    archived["participant_states"] = {}
    for pid in present_participants:
        state_row = {part: closing_parts[pid][part] for part in STATE_PARTS}
        if isinstance(closing_parts[pid].get("state_psych"), str):
            state_row["state_psych"] = closing_parts[pid]["state_psych"]
        if isinstance(closing_parts[pid].get("derivation"), dict):
            state_row["derivation"] = copy.deepcopy(
                closing_parts[pid]["derivation"]
            )
        if pid in clothing_end:
            state_row["clothing_layers"] = copy.deepcopy(clothing_end[pid])
            if closing_parts[pid].get("clothing_change"):
                state_row["clothing_change"] = copy.deepcopy(
                    closing_parts[pid]["clothing_change"]
                )
        archived["participant_states"][pid] = state_row
    if beats is not None:
        archived["beats"] = copy.deepcopy(beats)
    if perceived_skeleton is not None:
        archived["perceived_skeleton"] = copy.deepcopy(perceived_skeleton)
        archived["perceived_prose"] = perceived_prose
    if abc_close is not None:
        archived["abc_close"] = copy.deepcopy(abc_close)
    if axes_close is not None:
        archived["axes_close"] = copy.deepcopy(axes_close)
    if task_outcome is not None:
        archived["task_outcome"] = copy.deepcopy(task_outcome)
    if isinstance(closing.get("fulfilment_reviews"), list):
        archived["fulfilment_reviews"] = copy.deepcopy(closing["fulfilment_reviews"])
    if isinstance(closing.get("next_step_review"), list):
        archived["next_step_review"] = copy.deepcopy(closing["next_step_review"])
    if "time_budget" in closing:
        archived["time_budget"] = copy.deepcopy(closing["time_budget"])
    if "excitement_satiety" in closing:
        archived["excitement_satiety"] = copy.deepcopy(closing["excitement_satiety"])
    if "constraint_outcome" in closing and closing["constraint_outcome"] is not None:
        archived["constraint_outcome"] = copy.deepcopy(closing["constraint_outcome"])

    (
        personal_writes,
        pairs_write,
        threats_write,
        fact_log,
        settled,
        compute_result,
        progression_write,
    ) = _prepare_close_settlement(paths, current)
    if fact_log:
        archived["facts"] = fact_log
    if compute_result is not None:
        archived["compute"] = _compute_document(seg_id, compute_result)

    # Light promotions write through the same transaction: new
    # character file, insider registry (below), achieved coordinate
    # renamed seat -> character_id in the progression write, and
    # obedience starting at the segment's highest coerced tier.
    promotion_characters = {}
    if abc_close is not None and abc_close.get("light_promotions"):
        if progression_write is None:
            progression_write = _load_progression(paths)
        if pairs_write is None:
            pairs_write = _load_pairs_state(paths) or {
                "owned_by": "engine", "current": {}, "ledger": [],
            }
        for promo in abc_close["light_promotions"]:
            cid = promo["character_id"]
            promotion_characters[cid] = {
                "id": cid,
                "profile": {"core": promo["identity"]},
                "psych_state": promo["identity"],
                "relations": {},
                "params": {
                    "baselines": {"libido": 40, "shame": 30,
                                  "sleepiness": 50, "alertness": 40},
                    "sensitivity": dict(config_mod.load_config(paths.root).get("sensitivity") or {}),
                    "cycle": "none",
                },
                "records": [],
                "refreshed_at": str(current.get("end") or ""),
            }
            coordinates = progression_write.setdefault("coordinates", {})
            seat_coords = coordinates.pop(promo["seat"], None) or {}
            coord = promo["coordinate"]
            entry = seat_coords or {
                a: {"b": 0, "c": 0} for a in ("A1", "A2", "A3")
            }
            entry[coord["a"]] = {"b": coord["b"], "c": coord["c"]}
            coordinates[cid] = entry
            start = promo["obedience_start"]
            if start:
                current_pairs = pairs_write.setdefault("current", {})
                cell = current_pairs.setdefault(_protagonist, {}).setdefault(
                    cid, {"obedience": 0, "intimacy": 0, "suspicion": 0}
                )
                cell["obedience"] = cell.get("obedience", 0) + start
                pairs_write.setdefault("ledger", []).append({
                    "timestamp": str(current.get("end") or ""),
                    "from": _protagonist,
                    "to": cid,
                    "parameter": "obedience",
                    "delta": start,
                    "formula": "obedience +%s: light participant invited across the line, archive start" % start,
                    "fact_ref": "light_promotion/%s/%s" % (seg_id, promo["seat"]),
                })

    cockpit_writes, cockpit_log_entries = plan_close_writeback(
        paths, closing, world, seg_id
    )
    if perceived_prose and _protagonist in cockpit_writes:
        _rec = cockpit_writes[_protagonist]
        _rec["narrative_digest"] = skeleton_mod.apply_digest_prose(
            _rec.get("narrative_digest"), perceived_prose
        )
    # v1.97: keep protagonist compartment clothing stamps fresh even
    # when the close writeback does not name that cockpit (layers
    # cockpits ride along).
    for _cid in config_mod.layer_characters(paths.root):
        if _cid in cockpit_writes or _cid not in clothing_end:
            continue
        _cpath = paths.protagonist_compartment(_cid)
        if _cpath.is_file():
            _record = read_json(_cpath)
            if isinstance(_record, dict):
                _record["clothing_layers"] = copy.deepcopy(clothing_end[_cid])
                cockpit_writes[_cid] = _record
    beh_doc, beh_completed = prepare_clock(paths, current.get("end"))
    assert_handover_clear(beh_doc)

    tx = Transaction(datadir)
    if new_records:
        stage_record_appends(tx, paths, new_records)
    tx.write_json(relpath("archive", "segment_%s.json" % seg_id), archived)
    tx.write_json("world.json", world)
    tx.write_json("day.json", day)
    if appointments_doc is not None:
        tx.write_json("appointments.json", appointments_doc)
    for pid in present_participants:
        tx.write_json(relpath("characters", "%s.json" % pid), characters[pid])
    tx.delete("segment_current.json")
    _stage_settlement(tx, personal_writes, pairs_write, threats_write)
    if progression_write is not None:
        tx.write_json("progression.json", progression_write)
    for _cid, _doc in promotion_characters.items():
        tx.write_json(relpath("characters", "%s.json" % _cid), _doc)
    if abc_close is not None and (
        abc_close["insider_conversions"] or promotion_characters
    ):
        _insiders = abc_mod.load_insiders(paths.root)
        for _actor in list(abc_close["insider_conversions"]) + list(
            promotion_characters
        ):
            if _actor not in _insiders:
                _insiders.append(_actor)
        tx.write_json(
            "insiders.json",
            {"insiders": _insiders, "updated_by_segment": seg_id},
        )
    if fact_log:
        _stage_fact_log(tx, paths, seg_id, fact_log)
    if compute_result is not None:
        tx.write_json(relpath("work", seg_id, "compute.json"), archived["compute"])
    for cid, record in cockpit_writes.items():
        tx.write_json(relpath("compartments", "%s.json" % cid), record)
    _pipeline_advance(tx, paths, seg_id, pipe_record, "closed")
    if beh_completed:
        tx.write_json("behaviors.json", beh_doc)
    hashes = tx.commit()
    for cid, entry in cockpit_log_entries.items():
        append_update_log(datadir, cid, entry)
    closed = {
        "segment_id": seg_id,
        "world_version": new_version,
        "advanced": bool(advance),
        "settled": settled,
        "compartments": sorted(cockpit_writes),
        "character_writebacks": character_writebacks,
        "abc_close": abc_close,
        "axes_close": axes_close,
        "task_outcome": task_outcome,
    }
    if beh_doc is not None:
        closed["behaviors_completed"] = beh_completed
    if close_warnings:
        closed["warnings"] = close_warnings
    return closed, hashes, None


def run_status(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    world = read_json(paths.world)
    day = read_json_optional(paths.day) or {"segments": []}
    segments = []
    for seg in day.get("segments") or []:
        segments.append({"id": seg.get("id"), "status": seg.get("status")})
    work_dirs = []
    if paths.work.is_dir():
        for child in sorted(paths.work.iterdir()):
            if child.is_dir():
                work_dirs.append(child.name)
    current = world.get("current_segment_id")
    if current is None and paths.segment_current.exists():
        cur = read_json_optional(paths.segment_current) or {}
        current = cur.get("segment_id")
    payload = {
        "world_time": world.get("world_time"),
        "current_segment": current,
        "segments": segments,
        "work_dirs": work_dirs,
    }
    return payload, {}, None


def run_compartment_touch(datadir, payload_path):
    """Append one cockpit writeback for a frontend exchange or a perturbation.

    Segment close writes its own log row. This command does not advance
    world.version. The fact refs are rebound to the world as it stands.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(payload_path)
    world = read_json(paths.world)
    record, log_entry = apply_touch(paths, payload, world)
    character_id = record["character_id"]
    _row = ((world or {}).get("characters") or {}).get(character_id) or {}
    if isinstance(_row.get("clothing_layers"), dict):
        record["clothing_layers"] = copy.deepcopy(_row["clothing_layers"])
    tx = Transaction(datadir)
    tx.write_json(relpath("compartments", "%s.json" % character_id), record)
    hashes = tx.commit()
    if log_entry is not None:
        append_update_log(datadir, character_id, log_entry)
    from engine.records import read_update_log

    situation = record.get("current_situation") or {}
    return {
        "character_id": character_id,
        "trigger": log_entry["trigger"] if log_entry else payload.get("trigger"),
        "world_version": situation.get("as_of_world_version"),
        "checksum": cockpit_checksum(record),
        "update_log_length": len(read_update_log(paths, character_id)),
    }, hashes, None


def run_replan(datadir, record_path):
    """Apply one protagonist replan after the cockpit writeback.

    Validation finishes before any write. A rejected record leaves
    day.json, the archive, and the protagonist cockpit untouched.
    """
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(record_path)
    new_day, record, audit_doc, supersede = plan_replan(paths, payload)
    after_segment = record["after_segment"]
    character_id = record["character_id"]
    if "axis_adoption" in record:
        record_rel = adoption_record_rel(
            after_segment, record["axis_adoption"]["perturbations"][-1]
        )
    else:
        record_rel = replan_record_rel(after_segment)
    tx = Transaction(datadir)
    tx.write_json("day.json", new_day)
    extra = None
    superseded_info = None
    if supersede is not None:
        # The superseded segment-end record keeps its content under
        # the superseded name in the same commit that overwrites the
        # plain slot, and the audit entry carries its digest.
        tx.write_json(supersede["superseded_rel"], supersede["record"])
        superseded_info = {
            "record": supersede["record_rel"],
            "digest": supersede["digest"],
            "archived_as": supersede["superseded_rel"],
        }
        extra = {"superseded_replan": superseded_info}
    tx.write_json(record_rel, record)
    # v1.80: the replan list lives in the cold layer, not the protagonist cockpit.
    tx.write_json("audit/replans.json", audit_doc)
    hashes = tx.commit()
    append_update_log(datadir, character_id, replan_log_entry(record))
    result = {
        "after_segment": after_segment,
        "character_id": character_id,
        "adjustments": len(record["adjustments"]),
        "day_version": new_day["version"],
        "record": record_rel,
        "applied_digest": record["applied_digest"],
    }
    if superseded_info is not None:
        result["superseded"] = superseded_info
    return result, hashes, extra


def run_day_refresh(datadir, refresh_path):
    """Apply one character's day-change refresh (v1.80).

    Runs at the seam after axis adoption, before the first segment of
    the day opens. Stamps refreshed_at, optionally replaces
    psych_state (absolutes re-priced by the scan), files the two-part
    reflection as a day_reflection record (the previous one is
    superseded), and rolls the protagonist layers.
    """
    from engine.dayrefresh import plan_day_refresh

    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(refresh_path)
    plan = plan_day_refresh(paths, payload)
    character_id = plan["character_id"]
    tx = Transaction(datadir)
    tx.write_json(relpath("characters", "%s.json" % character_id), plan["character"])
    new_records = []
    if plan["reflection_record"] is not None:
        new_records.append(plan["reflection_record"])
    updates = {rid: "superseded" for rid in plan["supersede_ids"]}
    if new_records or updates:
        stage_record_appends(tx, paths, new_records, status_updates=updates)
    if plan["cockpit"] is not None:
        tx.write_json(
            relpath("compartments", "%s.json" % character_id), plan["cockpit"]
        )
    hashes = tx.commit()
    result = {
        "character": character_id,
        "date": plan["date"],
        "refreshed_at": plan["date"],
        "reflection": bool(plan["reflection_record"]),
        "superseded_reflections": plan["supersede_ids"],
        "layers": plan["cockpit"] is not None,
    }
    return result, hashes, None


def _archive_file_segment_id(path):
    stem = path.stem
    if stem.startswith("segment_"):
        return stem[len("segment_") :]
    return stem


def _load_verify_watermark(paths):
    if not paths.verify_state.is_file():
        raise EngineError(
            "verify_watermark_missing",
            "no verify watermark at %s; run a full verify first"
            % paths.rel(paths.verify_state),
        )
    doc = read_json(paths.verify_state)
    if not isinstance(doc, dict) or not isinstance(doc.get("segments"), dict):
        raise EngineError(
            "verify_watermark_missing",
            "verify watermark at %s is malformed; run a full verify first"
            % paths.rel(paths.verify_state),
        )
    return doc


def _write_verify_watermark(paths, archive_files):
    doc = {
        "updated_at": now_iso(),
        "segments": {
            _archive_file_segment_id(p): sha for p, sha in archive_files
        },
    }
    target = paths.verify_state
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(encode_json(doc))
    tmp.replace(target)


def _finding_signature(finding):
    """Stable identity of one finding: its whole canonical JSON.

    A stock finding baselined today stops matching the moment any
    field (kind, segment, path, detail, ...) changes, so a changed
    or new problem always surfaces as a fresh, blocking finding.
    """
    canonical = json.dumps(
        finding, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return sha256_text(canonical)


def _load_verify_baseline(paths):
    """Signatures of known stock findings, or None when no baseline.

    A malformed baseline refuses loudly rather than silently
    unmasking (or masking) findings.
    """
    if not paths.verify_baseline.is_file():
        return None
    doc = read_json(paths.verify_baseline)
    if not isinstance(doc, dict) or not isinstance(doc.get("findings"), list):
        raise EngineError(
            "verify_baseline_invalid",
            "verify baseline at %s is malformed"
            % paths.rel(paths.verify_baseline),
        )
    signatures = set()
    for entry in doc["findings"]:
        if not isinstance(entry, dict) or not isinstance(
            entry.get("finding"), dict
        ):
            raise EngineError(
                "verify_baseline_invalid",
                "verify baseline at %s has a malformed entry"
                % paths.rel(paths.verify_baseline),
            )
        # Recompute from the stored finding; never trust a stored
        # signature to match a finding it was not taken from.
        signatures.add(_finding_signature(entry["finding"]))
    return signatures


def _write_verify_baseline(paths, findings):
    doc = {
        "version": 1,
        "updated_at": now_iso(),
        "findings": [
            {"signature": _finding_signature(finding), "finding": finding}
            for finding in findings
        ],
    }
    target = paths.verify_baseline
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(encode_json(doc))
    tmp.replace(target)


# Checks an incremental verify skips because they recompute over the
# whole archive history. They are named in the incremental output's
# `skipped_checks`, never dropped silently.
INCREMENTAL_SKIPPED_CHECKS = [
    "version_chain_gap",
    "unresolved_unreferenced",
    "combination_repeated",
    "fulfilment",
    "settlement_refs",
    "anomaly_registration",
    "c12b",
]



def _clothing_findings(paths, world, day, archives):
    """v1.97 clothing consistency: derived text, layer shape,
    weather band, compartment stamps.  Unarmed datasets/persons
    (no clothing_layers anywhere) produce nothing."""
    findings = []
    characters = (world or {}).get("characters") or {}
    armed = {
        cid: row for cid, row in characters.items()
        if isinstance(row, dict) and isinstance(row.get("clothing_layers"), dict)
    }
    weather_doc = clothing_mod.load_weather(paths.root)
    if armed and weather_doc is None:
        findings.append({
            "kind": "clothing_weather_missing",
            "detail": "clothing_layers armed but no weather.json registered",
        })
    for cid, row in sorted(armed.items()):
        try:
            clothing_mod.validate_layers(row["clothing_layers"], what=cid)
        except EngineError as exc:
            findings.append({"kind": "clothing_invalid", "character_id": cid,
                             "detail": exc.detail})
            continue
        derived = clothing_mod.derive_clothing_text(row["clothing_layers"])
        if row.get("clothing") != derived:
            findings.append({
                "kind": "clothing_text_mismatch", "character_id": cid,
                "detail": "clothing %r != derived %r" % (row.get("clothing"), derived),
            })
        cpath = paths.protagonist_compartment(cid)
        if cpath.is_file():
            comp = read_json_optional(cpath) or {}
            if isinstance(comp.get("clothing_layers"), dict) and \
                    comp["clothing_layers"] != row["clothing_layers"]:
                findings.append({
                    "kind": "clothing_compartment_stale", "character_id": cid,
                    "detail": "compartment clothing_layers differ from world state",
                })
    if isinstance(weather_doc, dict):
        current = weather_doc.get("current") or {}
        if isinstance(current.get("high"), (int, float)):
            expected = clothing_mod.band_for_high(current["high"])
            if current.get("band") != expected:
                findings.append({
                    "kind": "clothing_band_mismatch",
                    "detail": "weather band %r != derived %r for high %s"
                              % (current.get("band"), expected, current["high"]),
                })
        for date_str, outfits in sorted((weather_doc.get("outfits") or {}).items()):
            for cid, layers in sorted((outfits or {}).items()):
                try:
                    clothing_mod.validate_layers(
                        layers, what="outfits %s %s" % (date_str, cid))
                except EngineError as exc:
                    findings.append({"kind": "clothing_invalid",
                                     "character_id": cid, "detail": exc.detail})
    for _p, arch in archives:
        for pid, state in sorted((arch.get("participant_states") or {}).items()):
            if isinstance(state, dict) and isinstance(state.get("clothing_layers"), dict):
                derived = clothing_mod.derive_clothing_text(state["clothing_layers"])
                if state.get("clothing") != derived:
                    findings.append({
                        "kind": "clothing_text_mismatch",
                        "segment_id": arch.get("segment_id"),
                        "character_id": pid,
                        "detail": "archived clothing %r != derived %r"
                                  % (state.get("clothing"), derived),
                    })
    return findings


def run_verify(datadir, mode="full", write_baseline=False):
    if mode not in ("full", "incremental"):
        raise EngineError("usage", "verify mode must be full or incremental")
    if write_baseline and mode != "full":
        raise EngineError(
            "usage", "--write-baseline only applies to a full verify"
        )
    paths = Paths(datadir)
    _require_datadir(paths)
    incremental = mode == "incremental"
    watermark = _load_verify_watermark(paths) if incremental else None
    findings = []

    world = read_json_optional(paths.world) or {}
    day = read_json_optional(paths.day) or {}
    current = read_json_optional(paths.segment_current)

    referenced = set()
    for seg in day.get("segments") or []:
        for pid in seg.get("participants") or []:
            referenced.add(str(pid))
    if current:
        for pid in current.get("participants") or []:
            referenced.add(str(pid))

    # Hash every archive file. Full mode parses all of them; incremental
    # mode parses only files the watermark has not seen at this sha.
    archive_files = []
    if paths.archive.is_dir():
        for p in sorted(paths.archive.glob("segment_*.json")):
            if p.is_file():
                archive_files.append((p, sha256_bytes(p.read_bytes())))
    changed_ids = None
    if incremental:
        known = watermark.get("segments") or {}
        changed_ids = {
            _archive_file_segment_id(p)
            for p, sha in archive_files
            if known.get(_archive_file_segment_id(p)) != sha
        }

    archives = []
    for p, _sha in archive_files:
        if incremental and _archive_file_segment_id(p) not in changed_ids:
            continue
        try:
            archives.append((p, read_json(p)))
        except EngineError as e:
            findings.append(
                {
                    "kind": "invalid_archive",
                    "path": paths.rel(p),
                    "detail": e.detail,
                }
            )

    for _p, arch in archives:
        for pid in arch.get("participants") or []:
            referenced.add(str(pid))

    for pid in sorted(referenced):
        if not paths.character(pid).is_file():
            findings.append(
                {
                    "kind": "missing_character_file",
                    "character_id": pid,
                    "detail": "character file missing for %s" % pid,
                }
            )

    versions = []
    for p, arch in archives:
        ver = arch.get("world_version")
        if ver is None:
            findings.append(
                {
                    "kind": "missing_world_version",
                    "path": paths.rel(p),
                    "detail": "archived segment has no world_version",
                }
            )
        else:
            try:
                versions.append(int(ver))
            except (TypeError, ValueError):
                findings.append(
                    {
                        "kind": "missing_world_version",
                        "path": paths.rel(p),
                        "detail": "archived segment world_version is not an int",
                    }
                )
    if not incremental:
        versions.sort()
        for a, b in zip(versions, versions[1:]):
            if b != a + 1:
                findings.append(
                    {
                        "kind": "version_chain_gap",
                        "detail": "world version chain gap between %s and %s" % (a, b),
                        "from": a,
                        "to": b,
                    }
                )

        unresolved = world.get("unresolved") or []
        segment_blobs = []
        if current is not None:
            segment_blobs.append(json.dumps(current, ensure_ascii=False))
        for _p, arch in archives:
            segment_blobs.append(json.dumps(arch, ensure_ascii=False))
        for seg in day.get("segments") or []:
            segment_blobs.append(json.dumps(seg, ensure_ascii=False))
        haystack = "\n".join(segment_blobs)
        for item in unresolved:
            uid = _unresolved_id(item)
            if uid and uid not in haystack:
                findings.append(
                    {
                        "kind": "unresolved_unreferenced",
                        "id": uid,
                        "detail": "unresolved item %s referenced by no segment" % uid,
                    }
                )

    # Work-dir scans (compartments, beats, packages) are scoped the
    # same way in incremental mode: the open segment plus the segments
    # whose archives changed since the watermark.
    work_scope = None
    if incremental:
        work_scope = set(changed_ids)
        current_id = _current_segment_id(world, current)
        if current_id:
            work_scope.add(str(current_id))

    if paths.work.is_dir():
        for work_seg in sorted(paths.work.iterdir()):
            if work_scope is not None and work_seg.name not in work_scope:
                continue
            comp_dir = work_seg / "compartments"
            if not comp_dir.is_dir():
                continue
            for cpath in sorted(comp_dir.glob("*.json")):
                try:
                    comp = read_json(cpath)
                except EngineError as e:
                    findings.append(
                        {
                            "kind": "invalid_compartment",
                            "path": paths.rel(cpath),
                            "detail": e.detail,
                        }
                    )
                    continue
                if not isinstance(comp, dict):
                    findings.append(
                        {
                            "kind": "compartment_extra_keys",
                            "character_id": cpath.stem,
                            "keys": [],
                            "detail": "compartment is not an object",
                        }
                    )
                    continue
                extra = sorted(k for k in comp.keys() if k not in COMPARTMENT_KEYS)
                if extra:
                    findings.append(
                        {
                            "kind": "compartment_extra_keys",
                            "character_id": cpath.stem,
                            "keys": extra,
                            "detail": "compartment extra keys: %s" % ", ".join(extra),
                        }
                    )
                findings.extend(
                    _drive_provenance_findings(
                        work_seg.name,
                        cpath.stem,
                        comp,
                        paths,
                        world,
                        current_seg_id=_current_segment_id(world, current),
                    )
                )

    findings.extend(_beat_record_findings(paths, current, day, work_scope))
    findings.extend(
        _tendency_options_unused_findings(paths, current, day, work_scope)
    )
    if not incremental:
        findings.extend(_fulfilment_findings(paths))
    findings.extend(_stale_perturbation_findings(paths))
    findings.extend(_axis_gap_findings(day))
    if not incremental:
        findings.extend(_combination_repeated_findings(archives, current, day))
    findings.extend(_seed_executor_findings(archives))
    findings.extend(_fact_participant_findings(archives))
    findings.extend(_derivation_writeback_findings(archives, paths))
    findings.extend(_pipeline_findings(paths, current, archives))
    findings.extend(_direction_inputs_findings(archives))
    if not incremental:
        findings.extend(_c12b_findings(archives, paths))
    findings.extend(_direction_proof_findings(archives))
    findings.extend(_schedule_fact_findings(archives, current, paths))
    findings.extend(_cast_draw_findings(paths, current, archives))
    findings.extend(_passby_findings(paths, current, archives))
    findings.extend(_ignition_findings(paths, current, archives))
    findings.extend(_abc_findings(paths, current, archives))
    findings.extend(_axes_findings(paths, current, archives))
    findings.extend(_params_findings(paths))
    if not incremental:
        findings.extend(
            _settlement_ref_findings(paths, world, day, current, archives)
        )
        findings.extend(
            _anomaly_registration_findings(paths, world, day, current, archives)
        )
    findings.extend(cockpit_findings(paths, world))
    findings.extend(cabin_mod.dialogue_findings(paths))
    findings.extend(_clothing_findings(paths, world, day, archives))
    findings.extend(replan_findings(paths, day))
    findings.extend(behavior_findings(paths))
    findings.extend(_storage_layer_findings(paths))
    findings.extend(_pushed_record_uncited_findings(paths, work_scope))
    findings.extend(_shared_knowledge_findings(paths))

    if not incremental:
        # A full verify re-writes the watermark whatever it found:
        # the watermark records which archive versions have been
        # checked, not which ones passed.
        _write_verify_watermark(paths, archive_files)
        if write_baseline:
            _write_verify_baseline(paths, findings)
        baseline = _load_verify_baseline(paths)
        if baseline is None:
            return {"findings": findings}, {}, None
        # Known stock findings (legacy records judged by a newer
        # caliber; already-happened history is not rewritten) are
        # reported under baseline_findings and do not block. Any
        # finding whose signature is not baselined still blocks.
        blocking = [
            finding
            for finding in findings
            if _finding_signature(finding) not in baseline
        ]
        baselined = [
            finding
            for finding in findings
            if _finding_signature(finding) in baseline
        ]
        result = {
            "findings": blocking,
            "baseline_findings": baselined,
            "baseline_count": len(baselined),
        }
        if write_baseline:
            result["baseline_written"] = paths.rel(paths.verify_baseline)
        return result, {}, None
    return {
        "findings": findings,
        "mode": "incremental",
        "segments_checked": len(changed_ids),
        "skipped_checks": list(INCREMENTAL_SKIPPED_CHECKS),
    }, {}, None


# Volume tripwires for the hot layer (v1.80). Armed only on migrated
# datasets (a record store exists): legacy datasets keep their
# pre-v1.80 verify profile untouched.
HOT_COMPARTMENT_LIMIT = 30000
HOT_CHARACTER_LIMIT = 20000


def _storage_layer_findings(paths):
    from engine.records import store_present

    if not store_present(paths):
        return []
    findings = []
    cockpit_path = paths.protagonist_compartment(config_mod.protagonist_id(paths.root))
    if cockpit_path.is_file():
        chars = len(cockpit_path.read_text(encoding="utf-8"))
        if chars > HOT_COMPARTMENT_LIMIT:
            findings.append(
                {
                    "kind": "storage_bloat",
                    "path": paths.rel(cockpit_path),
                    "detail": "compartments/<protagonist>.json is %s chars; the "
                    "hot-layer limit is %s" % (chars, HOT_COMPARTMENT_LIMIT),
                }
            )
    if paths.characters.is_dir():
        for path in sorted(paths.characters.glob("*.json")):
            if not path.is_file():
                continue
            chars = len(path.read_text(encoding="utf-8"))
            if chars > HOT_CHARACTER_LIMIT:
                findings.append(
                    {
                        "kind": "storage_bloat",
                        "character_id": path.stem,
                        "path": paths.rel(path),
                        "detail": "character file %s is %s chars; the "
                        "hot-layer limit is %s"
                        % (path.stem, chars, HOT_CHARACTER_LIMIT),
                    }
                )
    return findings


def _shared_knowledge_findings(paths):
    """Co-actor unawareness audit (v1.92, user ruling 2026-12-16).

    A record entry may cite another person's escalated behavior only
    with a structured basis: knowledge_refs [{actor, segment_id}]
    (segment_id defaults to the record's own). The basis must be
    proven by that segment's beats — a filed witness, a
    multi-actor-rung co-landing, or an accepted invitation.
    Entries without knowledge_refs (all stock) are not audited.
    """
    findings = []
    records_dir = paths.root / "records"
    if not records_dir.is_dir():
        return findings
    table, _sha = abc_mod.load_table(paths.root)
    pairs_cache = {}

    def proven_pairs(seg_id):
        if seg_id not in pairs_cache:
            pairs = set()
            beats = read_json_optional(paths.beats(seg_id))
            for beat in beats if isinstance(beats, list) else []:
                if isinstance(beat, dict):
                    pairs |= shared_knowledge_pairs(beat, table)
            pairs_cache[seg_id] = pairs
        return pairs_cache[seg_id]

    for rpath in sorted(records_dir.glob("*.jsonl")):
        try:
            lines = rpath.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or "knowledge_refs" not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            knower = str(record.get("character") or rpath.stem)
            for ref in record.get("knowledge_refs") or []:
                if isinstance(ref, dict):
                    actor = ref.get("actor")
                    seg_id = ref.get("segment_id") or record.get("segment_id")
                else:
                    actor, seg_id = ref, record.get("segment_id")
                if not actor or not seg_id:
                    findings.append({
                        "kind": "shared_knowledge_unproven",
                        "character_id": knower,
                        "detail": "record %s knowledge_ref %r lacks "
                                  "actor/segment_id"
                                  % (record.get("id"), ref),
                    })
                    continue
                if (knower, str(actor)) not in proven_pairs(str(seg_id)):
                    findings.append({
                        "kind": "shared_knowledge_unproven",
                        "character_id": knower,
                        "segment_id": str(seg_id),
                        "detail": "%s cites %s's escalated behavior in %s "
                                  "with no witness/co-landing/"
                                  "invitation basis (co-diced executors "
                                  "are mutually unaware by default)"
                                  % (knower, actor, seg_id),
                    })
    return findings


def _pushed_record_uncited_findings(paths, only_segments=None):
    """Consumption audit for pushed records nobody cited.

    Visibility only — an uncited push is reported, never blocks.

    v1.84 narrowing: day_reflection sub-items and outlook records
    have left this check's scope — their consumption is now a hard
    gate (pushed_response at first-grain freeze), and stock segments
    predate it.

    v1.85 narrowing (user ruling 2026-12-15): counterpart_recent
    gist seats also leave the scope. They are context, not an
    obligation to cite, and as standing noise they made every
    day-rollover full verify report findings, conflicting with the
    seam rule that generation waits for a clean verify. The
    remaining pushed record types (open commitments, pinned
    records) stay in scope, but only for segments whose packages
    carry the v1.84 marker: stock packages carry
    pushed_mandatory_refs inline, packages assembled after pack
    extraction carry the trace validation-side in package_refs/
    (the pack itself is marker-free); a package with neither was
    assembled before the narrowing and is not retroactively
    audited.
    """
    findings = []
    if not paths.work.is_dir():
        return findings
    for seg_dir in sorted(paths.work.iterdir()):
        if not seg_dir.is_dir():
            continue
        if only_segments is not None and seg_dir.name not in only_segments:
            continue
        packages_dir = seg_dir / "packages"
        if not packages_dir.is_dir():
            continue
        pushed = {}
        for pkg_path in sorted(packages_dir.glob("*.json")):
            try:
                package = read_json(pkg_path)
            except EngineError:
                continue
            if not isinstance(package.get("pushed_mandatory_refs"), list):
                ref_path = (
                    seg_dir / "package_refs" / pkg_path.name
                )
                if not ref_path.is_file():
                    continue
            seats = package.get("seats") or {}
            owner = package.get("character_id")
            for row in seats.get("open_commitments") or []:
                if isinstance(row, dict) and row.get("id"):
                    pushed.setdefault(str(row["id"]), owner)
            layers = seats.get("self_layers")
            if isinstance(layers, dict):
                for row in layers.get("pinned") or []:
                    if isinstance(row, dict) and row.get("id"):
                        pushed.setdefault(str(row["id"]), owner)
        if not pushed:
            continue
        cited = set()

        def collect(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "basis_refs" and isinstance(value, list):
                        cited.update(v for v in value if isinstance(v, str))
                    else:
                        collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)

        beats_path = seg_dir / "beats.json"
        if beats_path.is_file():
            try:
                collect(read_json(beats_path))
            except EngineError:
                pass
        comp_dir = seg_dir / "compartments"
        if comp_dir.is_dir():
            for comp_path in sorted(comp_dir.glob("*.json")):
                try:
                    collect(read_json(comp_path))
                except EngineError:
                    pass
        uncited = sorted(rid for rid in pushed if rid not in cited)
        if uncited:
            findings.append(
                {
                    "kind": "pushed_record_uncited",
                    "segment_id": seg_dir.name,
                    "record_ids": uncited,
                    "detail": "segment %s pushed records nobody cited: %s"
                    % (seg_dir.name, ", ".join(uncited)),
                }
            )
    return findings


def _cast_draw_findings(paths, current, archives):
    """Recompute recorded cast draws and reconcile rosters (v1.84).

    Segments without a basis.cast_draw record predate the draw (or
    their scene has none) and are skipped by the helper itself.
    """
    findings = []
    if isinstance(current, dict):
        findings.extend(cast_draw_findings_for_segment(paths, current))
    for _path, arch in archives or []:
        findings.extend(cast_draw_findings_for_segment(paths, arch))
    return findings


def _passby_findings(paths, current, archives):
    """Recompute recorded Passby pass-by rolls (v1.86).

    Segments without a basis.passby record predate the program roll
    (or had no pass-by boundary) and are skipped by the helper.
    """
    findings = []
    if isinstance(current, dict):
        findings.extend(passby_findings_for_segment(paths, current))
    for _path, arch in archives or []:
        findings.extend(passby_findings_for_segment(paths, arch))
    return findings


def _ignition_findings(paths, current, archives):
    """Recompute ignition records and reconcile direction/landings
    (v1.88). Segments without basis.ignition predate the switch (or
    attached no pool) and are skipped by the helper itself."""
    seeds = read_json_optional(paths.seeds) or {}
    findings = []
    records = []
    if isinstance(current, dict):
        records.append(current)
    records.extend(arch for _path, arch in archives or [])
    for seg in records:
        if not isinstance(seg, dict):
            continue
        beats = seg.get("beats")
        if not isinstance(beats, list):
            seg_id = seg.get("segment_id")
            beats = (
                read_json_optional(paths.beats(str(seg_id)))
                if seg_id
                else None
            )
        findings.extend(
            ignition_mod.ignition_findings_for_segment(
                paths, seg, seeds_doc=seeds, beats=beats
            )
        )
    return findings


def _abc_findings(paths, current, archives):
    """Recompute ABC table stamps (v1.87).

    A segment stamped at open carries the table hash it was graded
    under; if the dataset table has since changed, the segment is
    reported (abc_table_mismatch) rather than silently re-graded.
    Beat-level A/landed recomputation rides _beat_record_findings.
    """
    findings = []
    table, sha = abc_mod.load_table(paths.root)
    if table is None:
        return findings
    records = []
    if isinstance(current, dict):
        records.append(current)
    records.extend(arch for _path, arch in archives or [])
    for seg in records:
        if not isinstance(seg, dict):
            continue
        basis = seg.get("basis") if isinstance(seg.get("basis"), dict) else {}
        stamp = basis.get("abc") if isinstance(basis.get("abc"), dict) else None
        if stamp is None:
            continue
        # v2.1: additive tag landing bumped the table version;
        # segments graded under an older table version keep their
        # stamp (not re-graded, not a finding). Same-version hash
        # drift still reports.
        if stamp.get("version") not in (None, table.get("version")):
            continue
        if stamp.get("table_sha256") != sha:
            findings.append(
                {
                    "kind": "abc_table_mismatch",
                    "segment_id": str(seg.get("segment_id")),
                    "detail": "segment %s graded under abc table %s, "
                    "dataset table is %s"
                    % (seg.get("segment_id"), stamp.get("table_sha256"), sha),
                }
            )
    return findings



def _axes_findings(paths, current, archives):
    """Recompute axis table stamps.

    A segment stamped at open carries the table hashes it was
    graded under; a dataset table changed since is reported
    (axes_table_mismatch) rather than silently re-graded.
    Beat-level wake/ceiling recomputation rides _beat_record_findings.
    """
    findings = []
    axis_s_table, axis_s_sha = ss_mod.load_axis_s_table(paths.root)
    axis_z_table, axis_z_sha = ss_mod.load_axis_z_table(paths.root)
    if axis_s_table is None and axis_z_table is None:
        return findings
    records = []
    if isinstance(current, dict):
        records.append(current)
    records.extend(arch for _path, arch in archives or [])
    for seg in records:
        if not isinstance(seg, dict):
            continue
        basis = seg.get("basis") if isinstance(seg.get("basis"), dict) else {}
        stamp = basis.get("axes") if isinstance(basis.get("axes"), dict) else None
        if stamp is None:
            continue
        problems = []
        if stamp.get("axis_s_table_sha256") != axis_s_sha:
            problems.append(
                "axis S table %s != dataset %s" % (stamp.get("axis_s_table_sha256"), axis_s_sha)
            )
        if stamp.get("axis_z_table_sha256") != axis_z_sha:
            problems.append(
                "axis Z table %s != dataset %s"
                % (stamp.get("axis_z_table_sha256"), axis_z_sha)
            )
        if problems:
            findings.append(
                {
                    "kind": "axes_table_mismatch",
                    "segment_id": str(seg.get("segment_id")),
                    "detail": "segment %s graded under changed axis "
                    "tables: %s" % (seg.get("segment_id"), "; ".join(problems)),
                }
            )
    return findings


def run_behavior_add(datadir, behavior_path):
    """Record one determined behavior. Narrative text is not an input."""
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(behavior_path)
    doc, day = plan_add(paths, payload)
    tx = Transaction(datadir)
    tx.write_json("behaviors.json", doc)
    if day is not None:
        tx.write_json("day.json", day)
    hashes = tx.commit()
    stored = doc["behaviors"][-1]
    return {
        "id": stored["id"],
        "status": stored["status"],
        "version": doc["version"],
        "yield_trace": stored["yield_trace"],
    }, hashes, None


def run_behavior_list(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    return list_payload(paths), {}, None


def run_behavior_due(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    world = read_json(paths.world)
    return due_payload(paths, world.get("world_time")), {}, None


def run_behavior_settle(datadir, settlement_path):
    """Apply one settlement event. Closing prose is not read."""
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(settlement_path)
    world = read_json(paths.world)
    segment_id = None
    current = read_json_optional(paths.segment_current)
    if isinstance(current, dict):
        segment_id = current.get("segment_id")
    plan = plan_settle(paths, payload, world.get("world_time"), segment_id)
    tx = Transaction(datadir)
    tx.write_json("behaviors.json", plan["doc"])
    memory_records = []
    for cid, bundle in plan["memory"].items():
        entry = bundle["memory"]
        memory_records.append(
            {
                "character": cid,
                "type": "experience",
                "counterpart": None,
                "date": (entry.get("time") if isinstance(entry, dict) else None)
                or world.get("world_time"),
                "segment_id": segment_id,
                "status": "active",
                "text": entry.get("text") if isinstance(entry, dict) else str(entry),
                "source": entry.get("source") if isinstance(entry, dict) else None,
            }
        )
    if memory_records:
        stage_record_appends(tx, paths, memory_records)
    if segment_id:
        for cid, bundle in plan["ledger"].items():
            comp_path = paths.compartment(segment_id, cid)
            if not comp_path.is_file():
                continue
            compartment = read_json(comp_path)
            ledger = compartment.get("ledger")
            if not isinstance(ledger, list):
                compartment["ledger"] = []
            compartment["ledger"].append(bundle["ledger"])
            tx.write_json(
                relpath("work", segment_id, "compartments", "%s.json" % cid),
                compartment,
            )
    hashes = tx.commit()
    return plan["result"], hashes, None


def run_timeline_status(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    return load_timeline_state(paths), {}, None


def run_timeline_stop(datadir, payload_path):
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(payload_path)
    boundary_time, reason = validate_timeline_stop_payload(payload)
    next_state = plan_timeline_stop(load_timeline_state(paths), boundary_time, reason)
    tx = Transaction(datadir)
    tx.write_json("timeline_state.json", next_state)
    hashes = tx.commit()
    return next_state, hashes, None


def run_timeline_resume(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    current = read_json_optional(paths.segment_current)
    if isinstance(current, dict) and current.get("segment_id"):
        record = _load_pipeline_record(paths, str(current["segment_id"]))
        if record is not None and record.get("rewalk"):
            raise EngineError(
                "pipeline_rewalk_pending",
                "segment %s was rescripted and its derivation layer "
                "must be re-walked before the timeline resumes"
                % current["segment_id"],
            )
    next_state = plan_timeline_resume(load_timeline_state(paths))
    tx = Transaction(datadir)
    tx.write_json("timeline_state.json", next_state)
    hashes = tx.commit()
    return next_state, hashes, None


def run_perturb_add(datadir, perturbation_path):
    paths = Paths(datadir)
    _require_datadir(paths)
    payload = read_json(perturbation_path)
    validate_perturbation_input(payload)
    doc = _load_perturbations(paths)
    entry = {
        "id": _next_perturbation_id(doc["queue"]),
        "arrived_at": payload["arrived_at"],
        "source": payload["source"],
        "summary": payload["summary"],
        "affects_segments": list(payload["affects_segments"]),
        "boundary_time": payload["boundary_time"],
        "status": "pending",
        "applied_in_rescript": None,
        "dismissed_reason": None,
        "kind": payload.get("kind") or "other",
    }
    doc["queue"].append(entry)
    doc["version"] = int(doc["version"]) + 1
    validate_perturbations_document(doc)
    tx = Transaction(datadir)
    tx.write_json("perturbations.json", doc)
    hashes = tx.commit()
    return {
        "id": entry["id"],
        "status": "pending",
        "version": doc["version"],
    }, hashes, None


def run_perturb_list(datadir):
    paths = Paths(datadir)
    _require_datadir(paths)
    doc = _load_perturbations(paths)
    return {"version": doc["version"], "queue": doc["queue"]}, {}, None


def run_perturb_dismiss(datadir, perturbation_id, reason):
    paths = Paths(datadir)
    _require_datadir(paths)
    if not isinstance(reason, str) or not reason.strip():
        raise EngineError("invalid_perturbation", "reason must be a non-empty string")
    doc = _load_perturbations(paths)
    entry = _require_perturbation(doc, perturbation_id)
    if entry["status"] != "pending":
        raise EngineError(
            "perturbation_not_pending",
            "perturbation %s is %s" % (entry["id"], entry["status"]),
        )
    entry["status"] = "dismissed"
    entry["dismissed_reason"] = reason
    entry["applied_in_rescript"] = None
    doc["version"] = int(doc["version"]) + 1
    validate_perturbations_document(doc)
    tx = Transaction(datadir)
    tx.write_json("perturbations.json", doc)
    hashes = tx.commit()
    return {
        "id": entry["id"],
        "status": "dismissed",
        "version": doc["version"],
    }, hashes, None


def _grain_spans(current):
    """Map grain index -> (start, end) datetimes for a segment.

    Spans come from duration_min when every grain declares it, else
    from the grain window strings ("HH:MM-HH:MM"), anchored on the
    segment start and rolled a day forward across midnight.
    """
    import re as _re
    from datetime import timedelta

    grains = current.get("grains") or []
    seg_start = parse_iso8601(current.get("start"))
    spans = {}
    if seg_start is None:
        return spans
    ordered = sorted(
        (g for g in grains if isinstance(g, dict) and type(g.get("index")) is int),
        key=lambda g: g["index"],
    )
    if ordered and all(type(g.get("duration_min")) is int for g in ordered):
        cursor = seg_start
        for g in ordered:
            end = cursor + timedelta(minutes=g["duration_min"])
            spans[g["index"]] = (cursor, end)
            cursor = end
        return spans
    for g in ordered:
        window = str(g.get("window") or "").strip()
        match = _re.match(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$", window)
        if not match:
            continue
        sh, sm, eh, em = (int(x) for x in match.groups())
        start = seg_start.replace(hour=sh, minute=sm, second=0, microsecond=0)
        if start < seg_start:
            start = start + timedelta(days=1)
        end = start.replace(hour=eh, minute=em, second=0, microsecond=0)
        if end <= start:
            end = end + timedelta(days=1)
        spans[g["index"]] = (start, end)
    return spans


def _plan_rewalk(paths, current, rescript, entry):
    """Decide whether a rescript forces a pipeline re-walk (V21).

    A rescript that changes the roster, or any step at or after the
    boundary, leaves the segment's direction, grains and beat
    certifications describing a scene that no longer exists. The
    plan clears the derivation products of every grain whose span
    ends after the boundary (kept grains end at or before it) so
    the walk must be re-run for exactly the affected grains.
    Returns None when the rescript changes nothing of substance.
    """
    seg_id = str(current.get("segment_id"))
    old_participants = [str(p) for p in current.get("participants") or []]
    new_participants = [str(p) for p in rescript.get("participants") or []]
    boundary = parse_iso8601(entry.get("boundary_time"))
    changed = old_participants != new_participants
    if not changed and boundary is not None:
        old_steps = current.get("steps") or []
        new_steps = rescript.get("steps") or []
        for i in range(max(len(old_steps), len(new_steps))):
            old = old_steps[i] if i < len(old_steps) else None
            new = new_steps[i] if i < len(new_steps) else None
            ref = new if new is not None else old
            if ref is None or not isinstance(ref, dict):
                continue
            start = parse_iso8601(ref.get("start"))
            if start is not None and start >= boundary:
                if canonical_json(old) != canonical_json(new):
                    changed = True
                    break
    if not changed:
        return None
    roster_changed = set(old_participants) != set(new_participants)
    spans = _grain_spans(current)
    kept, cleared = [], []
    for idx in segment_grain_indexes(current):
        span = spans.get(idx)
        if span is not None and boundary is not None and span[1] <= boundary:
            kept.append(idx)
        else:
            cleared.append(idx)
    if roster_changed:
        kept, cleared = [], list(segment_grain_indexes(current))
    # A kept grain's certification is worth keeping only if the
    # products behind it satisfy the current roster's contract:
    # every participant holds a package and a frozen beat for it,
    # and on a multi-participant roster a beat record exists.
    # Certifications inherited from an earlier roster or contract
    # fail this check and are re-derived like any cleared grain.
    stored_beats = None
    if paths.beats(seg_id).is_file():
        stored_beats = read_json(paths.beats(seg_id)) or []
    valid_kept = []
    for g in kept:
        ok = True
        for pid in new_participants:
            if not paths.package(seg_id, pid, g).is_file():
                ok = False
                break
            comp_path = paths.compartment(seg_id, pid)
            if not comp_path.is_file():
                ok = False
                break
            comp = read_json(comp_path)
            if not any(
                isinstance(b, dict) and b.get("grain") == g
                for b in comp.get("frozen_beats") or []
            ):
                ok = False
                break
        if ok and len(new_participants) > 1 and not any(
            isinstance(r, dict) and r.get("grain") == g
            for r in stored_beats or []
        ):
            ok = False
        if ok:
            valid_kept.append(g)
        else:
            cleared.append(g)
    kept = valid_kept
    cleared = sorted(set(cleared))
    cleared_set = set(cleared)
    archive = {
        "perturbation_id": entry.get("id"),
        "boundary_time": entry.get("boundary_time"),
        "old_direction": copy.deepcopy(current.get("direction")),
        "old_grains": copy.deepcopy(current.get("grains")),
        "kept_grains": kept,
        "cleared_grains": cleared,
        "cleared_packages": {},
        "cleared_frozen_beats": {},
        "cleared_beat_records": [],
    }
    compartment_rewrites = {}
    package_deletes = []
    for pid in old_participants:
        cpath = paths.compartment(seg_id, pid)
        if cpath.is_file():
            compartment = read_json(cpath)
            frozen = compartment.get("frozen_beats") or []
            ledger = compartment.get("ledger") or []
            frozen_kept = [
                b
                for b in frozen
                if not (isinstance(b, dict) and b.get("grain") in cleared_set)
            ]
            ledger_kept = [
                item
                for item in ledger
                if not (isinstance(item, dict) and item.get("grain") in cleared_set)
            ]
            if len(frozen_kept) != len(frozen) or len(ledger_kept) != len(ledger):
                removed = [
                    b
                    for b in frozen
                    if isinstance(b, dict) and b.get("grain") in cleared_set
                ]
                if removed:
                    archive["cleared_frozen_beats"][pid] = copy.deepcopy(removed)
                compartment = copy.deepcopy(compartment)
                compartment["frozen_beats"] = frozen_kept
                compartment["ledger"] = ledger_kept
                compartment_rewrites[pid] = compartment
        for g in cleared:
            pkg = paths.package(seg_id, pid, g)
            if pkg.is_file():
                archive["cleared_packages"].setdefault(pid, {})[str(g)] = read_json(pkg)
                package_deletes.append(
                    relpath("work", seg_id, "packages", "%s__g%s.json" % (pid, g))
                )
    beats_kept = None
    if paths.beats(seg_id).is_file():
        stored = read_json(paths.beats(seg_id)) or []
        archive["cleared_beat_records"] = [
            r for r in stored if isinstance(r, dict) and r.get("grain") in cleared_set
        ]
        beats_kept = [
            r
            for r in stored
            if not (isinstance(r, dict) and r.get("grain") in cleared_set)
        ]
    compartment_creates = {}
    for pid in new_participants:
        if paths.compartment(seg_id, pid).is_file():
            continue
        compartment_creates[pid] = _seed_compartment(
            read_json(paths.character(pid))
        )
    # Stimulus/compute products describe the cleared beats; leaving
    # them behind would let close-time booking read shame/stimulus
    # facts for a scene that no longer exists.
    stimulus_deletes = []
    work_dir = paths.work_dir(seg_id)
    if work_dir.is_dir():
        for name in sorted(p.name for p in work_dir.iterdir()):
            if name == "compute.json" or (
                name.startswith("stimulus") and name.endswith(".json")
            ):
                stimulus_deletes.append(relpath("work", seg_id, name))
    return {
        "kept_grains": kept,
        "cleared_grains": cleared,
        "archive": archive,
        "compartment_rewrites": compartment_rewrites,
        "package_deletes": package_deletes,
        "stimulus_deletes": stimulus_deletes,
        "beats_kept": beats_kept,
        "compartment_creates": compartment_creates,
    }


def _apply_rewalk_plan(tx, paths, seg_id, plan):
    archive = plan["archive"]
    tx.write_json(
        relpath(
            "work", seg_id, "rewalk_archive", "%s.json" % archive["perturbation_id"]
        ),
        archive,
    )
    for pid, compartment in plan["compartment_rewrites"].items():
        tx.write_json(
            relpath("work", seg_id, "compartments", "%s.json" % pid), compartment
        )
    for pid, compartment in (plan.get("compartment_creates") or {}).items():
        tx.write_json(
            relpath("work", seg_id, "compartments", "%s.json" % pid), compartment
        )
    for rel in plan["package_deletes"]:
        tx.delete(rel)
    for rel in plan.get("stimulus_deletes") or []:
        tx.delete(rel)
    if plan["beats_kept"] is not None:
        if plan["beats_kept"]:
            tx.write_json(relpath("work", seg_id, "beats.json"), plan["beats_kept"])
        else:
            tx.delete(relpath("work", seg_id, "beats.json"))


def _apply_rewalk_span_invalidation(tx, paths, seg_id, current, pipe_record, new_grains):
    """During a re-walk, a kept grain whose window changed under the
    re-judged direction loses its kept status: its frozen beats and
    packages derived the old span, so they are cleared here and the
    grain joins the cleared set for sequential re-certification.
    Mutates pipe_record's rewalk block; the caller advances it."""
    rewalk = pipe_record.get("rewalk") or {}
    kept = list(rewalk.get("kept_grains") or [])
    if not kept:
        return
    archive = read_json_optional(
        paths.root
        / "work"
        / seg_id
        / "rewalk_archive"
        / ("%s.json" % rewalk.get("perturbation_id"))
    ) or {}
    old_windows = {
        g.get("index"): g.get("window")
        for g in archive.get("old_grains") or []
        if isinstance(g, dict)
    }
    new_windows = {
        g.get("index"): g.get("window")
        for g in new_grains or []
        if isinstance(g, dict)
    }
    stale = [g for g in kept if old_windows.get(g) != new_windows.get(g)]
    if not stale:
        return
    stale_set = set(stale)
    for pid in current.get("participants") or []:
        pid = str(pid)
        cpath = paths.compartment(seg_id, pid)
        if cpath.is_file():
            compartment = read_json(cpath)
            frozen = compartment.get("frozen_beats") or []
            remaining = [
                b
                for b in frozen
                if not (isinstance(b, dict) and b.get("grain") in stale_set)
            ]
            if len(remaining) != len(frozen):
                compartment = copy.deepcopy(compartment)
                compartment["frozen_beats"] = remaining
                tx.write_json(
                    relpath("work", seg_id, "compartments", "%s.json" % pid),
                    compartment,
                )
        for g in stale:
            if paths.package(seg_id, pid, g).is_file():
                tx.delete(
                    relpath("work", seg_id, "packages", "%s__g%s.json" % (pid, g))
                )
    rewalk["kept_grains"] = [g for g in kept if g not in stale_set]
    rewalk["cleared_grains"] = sorted(
        set(rewalk.get("cleared_grains") or []) | stale_set
    )
    pipe_record["rewalk"] = rewalk
    pipe_record["beats_certified"] = [
        g for g in (pipe_record.get("beats_certified") or []) if g not in stale_set
    ]


def _splice_rescript_tail(current, rescript):
    """Splice a tail rescript onto the open script (v1.82).

    A tail rescript carries `keep_through_step_index` and only the
    replacement tail in `steps`. The spliced document keeps the open
    script's steps[:keep+1] verbatim and appends the submitted tail;
    it then goes through the same full validation as a full rescript.
    Returns the keep index. Raises `invalid_rescript` on a bad splice.
    """
    keep = rescript.get("keep_through_step_index")
    if type(keep) is not int:
        raise EngineError(
            "invalid_rescript", "keep_through_step_index must be an int"
        )
    current_steps = current.get("steps")
    if not isinstance(current_steps, list) or not current_steps:
        raise EngineError(
            "invalid_rescript", "open segment has no steps to keep"
        )
    if keep < 0 or keep >= len(current_steps):
        raise EngineError(
            "invalid_rescript",
            "keep_through_step_index %s is out of range" % keep,
        )
    tail = rescript.get("steps")
    if not isinstance(tail, list) or not tail:
        raise EngineError(
            "invalid_rescript", "tail rescript steps must be a non-empty list"
        )
    prev_end = None
    for index, step in enumerate(tail):
        if not isinstance(step, dict):
            raise EngineError(
                "invalid_rescript", "tail step %s must be an object" % index
            )
        start = parse_iso8601(step.get("start"))
        end = parse_iso8601(step.get("end"))
        if start is None or end is None:
            raise EngineError(
                "invalid_rescript",
                "tail step %s needs ISO-8601 start and end" % index,
            )
        if prev_end is not None and start < prev_end:
            raise EngineError(
                "invalid_rescript", "tail steps overlap at step %s" % index
            )
        prev_end = end
    kept_last = current_steps[keep]
    kept_end = (
        parse_iso8601(kept_last.get("end")) if isinstance(kept_last, dict) else None
    )
    if kept_end is None:
        raise EngineError(
            "invalid_rescript", "last kept step has no ISO-8601 end"
        )
    first_start = parse_iso8601(tail[0].get("start"))
    if first_start < kept_end:
        raise EngineError(
            "invalid_rescript",
            "first tail step starts before the last kept step ends",
        )
    rescript["steps"] = list(current_steps[: keep + 1]) + list(tail)
    del rescript["keep_through_step_index"]
    return keep


def run_perturb_apply(
    datadir, perturbation_id, rescript_path, day_path=None, appointments_path=None
):
    paths = Paths(datadir)
    _require_datadir(paths)
    doc = _load_perturbations(paths)
    entry = _require_perturbation(doc, perturbation_id)
    if entry["status"] != "pending":
        raise EngineError(
            "perturbation_not_pending",
            "perturbation %s is %s" % (entry["id"], entry["status"]),
        )
    current = _load_current(paths)
    try:
        pipe_record = _pipeline_require(
            paths, current.get("segment_id"), ("scripted",), "perturb apply"
        )
    except EngineError as exc:
        # Re-entry during a pending rewalk: a segment regressed by
        # an earlier rescript may be rescripted again before its
        # rewalk completes; the new entry re-plans the regression.
        # Without this door a half-walked rewalk whose missing
        # products only a regression can create deadlocks — apply
        # is the regression's only trigger, and walking forward
        # needs those very products.
        # Pre-scripted stages (screened/directed/beaten) may also be
        # rescripted when the rescript changes the roster or any step
        # at/after the boundary: the regression below clears the
        # affected grains and re-walks from screened, exactly as a
        # scripted-stage roster change does. A rescript with no
        # substantive change at these stages is refused after the
        # rewalk plan is computed (see below) — there is no script
        # to stamp a plain rescript onto.
        record = _load_pipeline_record(paths, current.get("segment_id"))
        if (
            exc.code != "pipeline_stage"
            or record is None
            or record.get("stage") not in ("screened", "directed", "beaten")
        ):
            raise
        pipe_record = record
    rescript = read_json(rescript_path)
    require_object(rescript, "rescript", code="invalid_rescript")
    seg_id = current.get("segment_id")
    if rescript.get("segment_id") != seg_id:
        raise EngineError(
            "invalid_rescript",
            "rescript segment_id must match the open segment",
        )
    tail_keep = None
    if "keep_through_step_index" in rescript:
        tail_keep = _splice_rescript_tail(current, rescript)
    validate_rescript_boundary(
        current.get("steps"), rescript.get("steps"), entry["boundary_time"]
    )

    rewalk_plan = None
    if pipe_record is not None:
        rewalk_plan = _plan_rewalk(paths, current, rescript, entry)
        if rewalk_plan is None and pipe_record.get("stage") != "scripted":
            raise EngineError(
                "pipeline_stage",
                "perturb apply requires pipeline stage scripted; segment %s "
                "is at stage %s and the rescript changes neither the "
                "roster nor any step at/after the boundary"
                % (seg_id, pipe_record.get("stage")),
            )
        if rewalk_plan is not None:
            for field in (
                "direction",
                "grains",
                "based_on_inputs",
                "segment_class",
                "class_driver",
                "tendency_options",
            ):
                rescript.pop(field, None)

    revised_day = None
    day_archive_rel = None
    if day_path is not None:
        if not paths.day.is_file():
            raise EngineError("missing_file", "day.json")
        revised_day = read_json(day_path)
        validate_rescript_day(
            read_json(paths.day), revised_day, entry["boundary_time"]
        )
        day_archive_rel = _perturbation_file_archive_rel(entry["id"], "day")

    revised_appointments = None
    appt_archive_rel = None
    if appointments_path is not None:
        if not paths.appointments.is_file():
            raise EngineError("missing_file", "appointments.json")
        current_appointments = read_json(paths.appointments)
        revised_appointments = read_json(appointments_path)
        marked = validate_rescript_appointments(
            revised_appointments, current_appointments
        )
        _reject_ungated_fulfilment(
            paths, marked, _steps_by_segment(paths, rescript)
        )
        appt_archive_rel = _perturbation_file_archive_rel(entry["id"], "appointments")

    if isinstance(rescript.get("basis"), dict):
        validate_basis_constraint_field(rescript["basis"], segment=rescript)

    archive_rel = _perturbation_archive_rel(entry["id"], seg_id)
    for rel in (archive_rel, day_archive_rel, appt_archive_rel):
        if rel is None:
            continue
        if (paths.root / rel).exists():
            raise EngineError("perturbation_archive_exists", rel)

    new_segment_bytes = encode_json(rescript)
    segment_hash = sha256_bytes(new_segment_bytes)
    old_segment_bytes = paths.segment_current.read_bytes()
    new_day_bytes = None
    day_hash = None
    old_day_bytes = None
    if revised_day is not None:
        new_day_bytes = encode_json(revised_day)
        day_hash = sha256_bytes(new_day_bytes)
        old_day_bytes = paths.day.read_bytes()
    new_appt_bytes = None
    appt_hash = None
    old_appt_bytes = None
    if revised_appointments is not None:
        new_appt_bytes = encode_json(revised_appointments)
        appt_hash = sha256_bytes(new_appt_bytes)
        old_appt_bytes = paths.appointments.read_bytes()

    record = _applied_in_rescript_record(segment_hash, day_hash, appt_hash)
    entry["status"] = "applied"
    entry["applied_in_rescript"] = record
    entry["dismissed_reason"] = None
    if tail_keep is not None:
        entry["rescript_mode"] = "tail"
        entry["keep_through_step_index"] = tail_keep
    doc["version"] = int(doc["version"]) + 1
    validate_perturbations_document(doc)
    tx = Transaction(datadir)
    tx.write_bytes(archive_rel, old_segment_bytes)
    tx.write_bytes("segment_current.json", new_segment_bytes)
    archives = [archive_rel]
    replaced = ["segment"]
    if day_archive_rel is not None:
        tx.write_bytes(day_archive_rel, old_day_bytes)
        tx.write_bytes("day.json", new_day_bytes)
        archives.append(day_archive_rel)
        replaced.append("day")
    if appt_archive_rel is not None:
        tx.write_bytes(appt_archive_rel, old_appt_bytes)
        tx.write_bytes("appointments.json", new_appt_bytes)
        archives.append(appt_archive_rel)
        replaced.append("appointments")
    if rewalk_plan is not None:
        _apply_rewalk_plan(tx, paths, seg_id, rewalk_plan)
        _pipeline_regress_rewalk(
            tx,
            paths,
            seg_id,
            pipe_record,
            {
                "perturbation_id": entry["id"],
                "boundary_time": entry["boundary_time"],
                "kept_grains": rewalk_plan["kept_grains"],
                "cleared_grains": rewalk_plan["cleared_grains"],
            },
        )
    else:
        _pipeline_stamp_rescript(tx, paths, seg_id, pipe_record)
    tx.write_json("perturbations.json", doc)
    hashes = tx.commit()
    result = {
        "id": entry["id"],
        "status": "applied",
        "applied_in_rescript": record,
        "archive": archive_rel,
        "archives": archives,
        "replaced": replaced,
        "segment_id": seg_id,
        "version": doc["version"],
    }
    if tail_keep is not None:
        result["rescript_mode"] = "tail"
        result["keep_through_step_index"] = tail_keep
    if rewalk_plan is not None:
        result["rewalk"] = {
            "kept_grains": rewalk_plan["kept_grains"],
            "cleared_grains": rewalk_plan["cleared_grains"],
        }
    return result, hashes, None


# --- internals ---


def _empty_perturbations():
    return {"version": 0, "queue": []}


def _load_perturbations(paths):
    """Return the queue document. A missing file is an empty queue.

    A file that exists is validated. A bad shape raises `invalid_perturbation`
    and is not rewritten.
    """
    if not paths.perturbations.is_file():
        return _empty_perturbations()
    doc = read_json(paths.perturbations)
    validate_perturbations_document(doc)
    return doc


def _next_perturbation_id(queue):
    taken = set()
    highest = 0
    for entry in queue:
        eid = entry.get("id")
        if not isinstance(eid, str):
            continue
        taken.add(eid)
        if eid.startswith("pert-") and eid[5:].isdigit():
            highest = max(highest, int(eid[5:]))
    number = highest + 1
    while ("pert-%s" % number) in taken:
        number += 1
    return "pert-%s" % number


def _require_perturbation(doc, perturbation_id):
    if not isinstance(perturbation_id, str) or not perturbation_id.strip():
        raise EngineError("unknown_perturbation", "missing perturbation id")
    for entry in doc["queue"]:
        if entry["id"] == perturbation_id:
            return entry
    raise EngineError("unknown_perturbation", perturbation_id)


def _reject_archive_id(value, label):
    if not isinstance(value, str) or not value.strip():
        raise EngineError("invalid_id", "empty %s" % label)
    if value in (".", "..") or "/" in value or "\\" in value:
        raise EngineError("invalid_id", "invalid %s" % label)


def _perturbation_archive_rel(perturbation_id, segment_id):
    _reject_archive_id(perturbation_id, "perturbation id")
    _reject_archive_id(segment_id, "segment id")
    return "archive/perturbation_%s_segment_%s.json" % (perturbation_id, segment_id)


def _perturbation_file_archive_rel(perturbation_id, kind):
    _reject_archive_id(perturbation_id, "perturbation id")
    if kind not in ("day", "appointments"):
        raise EngineError("invalid_id", "invalid archive kind")
    return "archive/perturbation_%s_%s.json" % (perturbation_id, kind)


def _applied_in_rescript_record(segment_hash, day_hash=None, appointments_hash=None):
    """Identity of the files this apply wrote.

    Segment-only keeps the bare SHA-256 of `segment_current.json`. When
    day or appointments are also replaced, the value names each file in
    the order segment, day, appointments: `segment:<hex>+day:<hex>`.
    """
    if day_hash is None and appointments_hash is None:
        return segment_hash
    parts = ["segment:%s" % segment_hash]
    if day_hash is not None:
        parts.append("day:%s" % day_hash)
    if appointments_hash is not None:
        parts.append("appointments:%s" % appointments_hash)
    return "+".join(parts)


def _reject_ungated_fulfilment(paths, marked, steps_by_segment):
    """C4 gate for fulfilment claims on the apply change surface.

    `marked` is the incremental list from `validate_rescript_appointments`:
    status newly `fulfilled`, or a changed `criterion` on an entry whose
    status is `fulfilled`. Entries left off that list are not checked.
    Apply carries no review material. A marked entry with no archived
    review is `fulfilment_gate_failed`, and the detail points at
    `segment close`. A marked entry that already has an archived review
    still has to pass `validate_fulfilment_gate`.
    """
    if not marked:
        return
    code = "fulfilment_gate_failed"
    reviews = _archived_fulfilment_reviews(paths)
    covered = []
    for rev in reviews:
        aid = rev.get("appointment_id")
        if isinstance(aid, str) and aid.strip() and aid not in covered:
            covered.append(aid)
    missing = [key for key, _entry in marked if key not in covered]
    if missing:
        raise EngineError(
            code,
            "appointment %s is fulfilled without an archived fulfilment review; "
            "stamp fulfilment through segment close" % ", ".join(missing),
        )
    try:
        validate_fulfilment_gate(marked, reviews, steps_by_segment)
    except EngineError as err:
        if err.code != code or "segment close" in err.detail:
            raise
        raise EngineError(
            code, "%s; stamp fulfilment through segment close" % err.detail
        )


def _combination_repeated_findings(archives, current, day):
    """Signal when a segment repeats the previous archived combination.

    The participant set is the sorted participant ids. For each set, the
    segment is compared with the most recent earlier archived segment of
    that same set. Equal combination state sets (order and level ignored)
    produce one finding, combination_repeated:<earlier>:<later>. A legacy
    string limit_analysis has no combination and is not a match. The
    finding is a signal only.
    """
    day_index = {}
    if isinstance(day, dict):
        for i, seg in enumerate(day.get("segments") or []):
            if isinstance(seg, dict) and seg.get("id") is not None:
                day_index.setdefault(str(seg["id"]), i)

    by_id = {}

    def consider(obj, archived, fallback_order):
        if not isinstance(obj, dict):
            return
        seg_id = obj.get("segment_id")
        if not isinstance(seg_id, str) or not seg_id.strip():
            return
        parts = obj.get("participants")
        if not isinstance(parts, list) or not parts:
            return
        pair = tuple(sorted(str(pid) for pid in parts))
        if seg_id in day_index:
            sort_key = (0, day_index[seg_id], seg_id)
        else:
            sort_key = (1, fallback_order, seg_id)
        record = {
            "id": seg_id,
            "pair": pair,
            "states": combination_state_set(obj),
            "archived": archived,
            "sort": sort_key,
        }
        previous = by_id.get(seg_id)
        if previous is None or (archived and not previous["archived"]):
            by_id[seg_id] = record

    for _path, arch in archives:
        version = 0
        if isinstance(arch, dict) and type(arch.get("world_version")) is int:
            version = arch["world_version"]
        consider(arch, True, version)
    if isinstance(current, dict):
        consider(current, False, 10**9)

    ordered = sorted(by_id.values(), key=lambda record: record["sort"])
    grouped = {}
    for record in ordered:
        grouped.setdefault(record["pair"], []).append(record)

    findings = []
    for pair, segs in grouped.items():
        for index, seg in enumerate(segs):
            previous = None
            for earlier in segs[:index]:
                if earlier["archived"]:
                    previous = earlier
            if previous is None:
                continue
            if seg["states"] is None or previous["states"] is None:
                continue
            if seg["states"] != previous["states"]:
                continue
            findings.append(
                {
                    "kind": "combination_repeated:%s:%s" % (previous["id"], seg["id"]),
                    "segments": [previous["id"], seg["id"]],
                    "detail": (
                        "participant set %s repeats the combination of %s in %s"
                        % (",".join(pair), previous["id"], seg["id"])
                    ),
                }
            )
    return findings


def _stale_perturbation_findings(paths):
    """Report pending entries whose boundary_time is already behind world_time.

    Read-only. A missing file adds no finding. A bad file is reported and
    not rewritten. world_time must be ISO-8601; a non-ISO clock cannot have
    passed an ISO boundary. Equal instants are not stale.
    """
    if not paths.perturbations.is_file():
        return []
    try:
        doc = read_json(paths.perturbations)
        validate_perturbations_document(doc)
    except EngineError as err:
        return [
            {
                "kind": "invalid_perturbation",
                "path": paths.rel(paths.perturbations),
                "detail": err.detail,
            }
        ]
    world = read_json_optional(paths.world) or {}
    world_time = parse_iso8601(world.get("world_time") if isinstance(world, dict) else None)
    if world_time is None:
        return []
    findings = []
    for entry in doc["queue"]:
        if entry.get("status") != "pending":
            continue
        boundary = parse_iso8601(entry.get("boundary_time"))
        if boundary is None or not (world_time > boundary):
            continue
        findings.append(
            {
                "kind": "stale_perturbation:%s" % entry["id"],
                "id": entry["id"],
                "detail": "pending perturbation %s boundary_time is before world_time"
                % entry["id"],
            }
        )
    return findings


def _axis_gap_findings(day):
    """Report adjacent day segments whose ISO instants do not meet.

    Read-only. Neighbors are the `segments` list order. Both sides must
    parse as ISO-8601; the comparison is of instants, so two strings for
    the same moment are continuous. A missing or non-ISO side is not a
    finding. A clock-only axis and an axis that starts at the current
    segment are not required to begin at a fixed time of day.
    """
    if not isinstance(day, dict):
        return []
    segments = day.get("segments")
    if not isinstance(segments, list):
        return []
    findings = []
    for prev, nxt in zip(segments, segments[1:]):
        if not isinstance(prev, dict) or not isinstance(nxt, dict):
            continue
        end = prev.get("end")
        start = nxt.get("start")
        t_end = parse_iso8601(end) if isinstance(end, str) else None
        t_start = parse_iso8601(start) if isinstance(start, str) else None
        if t_end is None or t_start is None or t_end == t_start:
            continue
        prev_id = prev.get("id")
        next_id = nxt.get("id")
        findings.append(
            {
                "kind": "axis_gap",
                "from": prev_id,
                "to": next_id,
                "detail": "segment %s end does not meet segment %s start"
                % (prev_id, next_id),
            }
        )
    return findings


def _guard_basis(*bases, segment=None):
    """Shape-check basis fields before a commit. Raises before any write."""
    for basis in bases:
        validate_basis_open_goals(basis)
        if isinstance(basis, dict) and "excitement_satiety" in basis:
            validate_excitement_satiety(basis.get("excitement_satiety"))
        validate_basis_constraint_field(basis, segment=segment)


def _direction_already_present(current):
    """True when direction is already a non-empty object.

    That is the stock boundary for the constraint-field gates. An absent
    direction, null, or `{}` is not yet adopted.
    """
    direction = current.get("direction") if isinstance(current, dict) else None
    return isinstance(direction, dict) and len(direction) > 0


def _iter_constraint_field_owners(current, paths):
    """Yield (field, basis) for each stored constraint_field.

    The open segment basis is first. The work basis is second when it
    carries the key. Callers treat a new-shape value in either place as
    the field being present.
    """
    basis = current.get("basis") if isinstance(current, dict) else None
    if isinstance(basis, dict) and "constraint_field" in basis:
        yield basis.get("constraint_field"), basis
    seg_id = current.get("segment_id") if isinstance(current, dict) else None
    if not seg_id or paths is None:
        return
    work = read_json_optional(paths.work_basis(seg_id))
    if isinstance(work, dict) and "constraint_field" in work:
        yield work.get("constraint_field"), work


def _enforce_constraint_field_gate(current, paths, what):
    """Require a new-shape constraint_field before set-direction and assemble.

    Skipped when direction is already a non-empty object. A legacy prose
    object does not satisfy the gate. A bad new shape raises its own code
    before this reports the field missing.
    """
    if _direction_already_present(current):
        return
    saw_new = False
    for field, owner in _iter_constraint_field_owners(current, paths):
        validate_basis_constraint_field(owner, segment=current)
        if constraint_field_is_new_shape(field):
            saw_new = True
    if not saw_new:
        raise EngineError(
            "constraint_field_missing",
            "basis.constraint_field is required before %s" % what,
        )


def _all_characters(paths):
    """id → character object for every characters/<id>.json file."""
    found = {}
    folder = paths.characters
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("*.json")):
        obj = read_json_optional(path)
        if not isinstance(obj, dict):
            continue
        cid = obj.get("id")
        if not isinstance(cid, str) or not cid.strip():
            cid = path.stem
        found[str(cid)] = obj
    # v1.80: validators resolve `<CID>:memory:<i>` refs against the
    # record store through a derived in-memory view (never persisted).
    return attach_memory_views(paths, found)


def _enforce_constraint_outcome(paths, current, closing):
    """Require constraint_outcome when a stored field is the new shape.

    The marker is loss_of_control_levels on the segment basis or the work
    basis. A legacy prose field does not require the closing object. A
    present outcome is shape-checked either way.
    """
    requires = False
    for field, owner in _iter_constraint_field_owners(current, paths):
        if constraint_field_is_new_shape(field):
            validate_basis_constraint_field(owner, segment=current)
            requires = True
    present = isinstance(closing, dict) and "constraint_outcome" in closing
    outcome = closing.get("constraint_outcome") if present else None
    if requires and outcome is None:
        raise EngineError(
            "constraint_outcome_missing",
            "closing.constraint_outcome is required",
        )
    if outcome is not None:
        validate_constraint_outcome(
            outcome, _steps_by_segment(paths, current), _all_characters(paths)
        )


def _legacy_q34(paths, current):
    """True when a basis still carries the pre-beats.json q34_beats field.

    The value is not read. Presence alone is the legacy exemption.
    """
    basis = current.get("basis") if isinstance(current, dict) else None
    if isinstance(basis, dict) and "q34_beats" in basis:
        return True
    seg_id = current.get("segment_id") if isinstance(current, dict) else None
    if not seg_id:
        return False
    work_basis = read_json_optional(paths.work_basis(seg_id))
    return isinstance(work_basis, dict) and "q34_beats" in work_basis


def _update_marks_fulfilled(update):
    """True when this close update is what stamps the entry fulfilled.

    The new stamp is fulfilment_status "fulfilled". Setting the legacy
    boolean `fulfilled` to true is also an attempt to stamp it, so the
    gate runs and rejects the boolean form.
    """
    if not isinstance(update, dict):
        return False
    if update.get("fulfilment_status") == "fulfilled":
        return True
    return "fulfilled" in update and update.get("fulfilled") is True


def _apply_appointment_updates(doc, updates):
    """Merge closing.appointments onto a copy of the document.

    Each update names an existing reference key (`appointment_id`, or `id`
    when `appointment_id` is absent). Every other key is written onto that
    entry. Returns (new_doc, marked) where marked is the list of
    (ref_key, entry) this close stamps fulfilled, using the key after the
    merge.
    """
    code = "invalid_appointments"
    if not isinstance(updates, list):
        raise EngineError(code, "closing.appointments must be a list")
    if doc is None:
        doc = {"appointments": []}
    else:
        doc = copy.deepcopy(doc)
    if not isinstance(doc, dict):
        raise EngineError(code, "appointments.json must be an object")
    entries = doc.get("appointments")
    if not isinstance(entries, list):
        raise EngineError(code, "appointments must be a list")
    stamped = []

    def index():
        out = {}
        for i, entry in enumerate(entries):
            if isinstance(entry, dict):
                out[appointment_ref_key(entry, i)] = i
        return out

    for i, upd in enumerate(updates):
        if not isinstance(upd, dict):
            raise EngineError(code, "closing.appointments[%s] must be an object" % i)
        if "appointment_id" in upd:
            ref = upd.get("appointment_id")
        elif "id" in upd:
            ref = upd.get("id")
        else:
            raise EngineError(
                code, "closing.appointments[%s] missing appointment_id" % i
            )
        if not isinstance(ref, str) or not ref.strip():
            raise EngineError(
                code, "closing.appointments[%s].appointment_id is empty" % i
            )
        pos = index().get(ref)
        if pos is None:
            raise EngineError(code, "no appointment %s" % ref)
        entry = entries[pos]
        for key, value in upd.items():
            if key == "appointment_id":
                continue
            entry[key] = copy.deepcopy(value)
        if _update_marks_fulfilled(upd):
            stamped.append(id(entry))

    marked = []
    seen = set()
    for i, entry in enumerate(entries):
        if id(entry) not in stamped:
            continue
        if entry.get("fulfilment_status") != "fulfilled" and entry.get("fulfilled") is not True:
            continue
        key = appointment_ref_key(entry, i)
        if key in seen:
            continue
        seen.add(key)
        marked.append((key, entry))
    return doc, marked


def _steps_in_dir(directory):
    """segment_id → steps from `segment_*.json` in `directory`.

    A missing directory is an empty map. A file that cannot be read, is
    not an object, or has no `steps` list is skipped. The id is the
    object's `segment_id` when that is a non-empty string, otherwise
    the id in the file name. A later file in sorted order replaces an
    earlier file that yielded the same id.
    """
    index = {}
    directory = Path(directory)
    if not directory.is_dir():
        return index
    prefix = "segment_"
    for path in sorted(directory.glob("segment_*.json")):
        try:
            arch = read_json(path)
        except EngineError:
            continue
        if not isinstance(arch, dict):
            continue
        steps = arch.get("steps")
        if not isinstance(steps, list):
            continue
        seg_id = arch.get("segment_id")
        if not isinstance(seg_id, str) or not seg_id.strip():
            name = path.name
            if name.startswith(prefix) and name.endswith(".json"):
                seg_id = name[len(prefix) : -len(".json")]
            else:
                continue
        index[str(seg_id)] = steps
    return index


def _steps_by_segment(paths, current):
    """segment_id → steps list. The open segment replaces an archive of the same id."""
    index = _steps_in_dir(paths.archive)
    if isinstance(current, dict):
        seg_id = current.get("segment_id")
        steps = current.get("steps")
        if isinstance(seg_id, str) and seg_id.strip() and isinstance(steps, list):
            index[str(seg_id)] = steps
    return index


def _history_steps_by_segment(paths):
    """segment_id → steps from `<datadir>/history/segment_*.json`.

    Evidence annex for segments that predate the engine archive. File
    tolerance matches `_steps_in_dir`. This map does not replace archive
    ids; `_review_evidence_steps` keeps the archive copy.
    """
    return _steps_in_dir(paths.history)


def _review_evidence_steps(paths):
    """Steps a retroactive review may cite.

    Archived segments first. An annex id is added only when the archive
    has no steps for that id, so an annex file cannot shadow an archive
    file. The open segment is not included.
    """
    steps = _steps_by_segment(paths, None)
    for seg_id, annex_steps in _history_steps_by_segment(paths).items():
        if seg_id not in steps:
            steps[seg_id] = annex_steps
    return steps


def _appointments_for_close(paths, closing, current):
    """Validate and return the appointments document to write, or None.

    None means this close does not update appointments.json. Shape failures
    are `invalid_appointments`. Stamping an entry fulfilled runs
    `validate_fulfilment_gate` (`fulfilment_gate_failed`).
    """
    if "appointments" not in closing:
        return None
    if paths.appointments.is_file():
        raw = read_json(paths.appointments)
    else:
        raw = {"appointments": []}
    updated, marked = _apply_appointment_updates(raw, closing.get("appointments"))
    validate_appointments(updated)
    validate_fulfilment_gate(
        marked, closing.get("fulfilment_reviews"), _steps_by_segment(paths, current)
    )
    return updated


def _archived_fulfilment_reviews(paths):
    """Review objects stored on closed `archive/segment_*.json` files."""
    found = []
    if not paths.archive.is_dir():
        return found
    for path in sorted(paths.archive.glob("segment_*.json")):
        try:
            arch = read_json(path)
        except EngineError:
            continue
        if not isinstance(arch, dict):
            continue
        reviews = arch.get("fulfilment_reviews")
        if not isinstance(reviews, list):
            continue
        for rev in reviews:
            if isinstance(rev, dict):
                found.append(rev)
    return found


def _archived_review_ids(paths):
    found = set()
    for rev in _archived_fulfilment_reviews(paths):
        aid = rev.get("appointment_id")
        if isinstance(aid, str) and aid.strip():
            found.add(aid)
    return found


def _retroactive_review(entry):
    """The entry's retroactive review, or None when it is not one.

    `retroactive` must be boolean true. A missing review, a non-object,
    or any other `retroactive` value is not an attempt: the caller keeps
    the pre-C10 scan for that entry.
    """
    if not isinstance(entry, dict):
        return None
    review = entry.get("fulfilment_review")
    if not isinstance(review, dict):
        return None
    if review.get("retroactive") is not True:
        return None
    return review


def _retroactive_review_defect(key, entry, review, steps_by_segment):
    """Detail when a retroactive review does not clear the finding.

    None means it clears. The first failure wins, in the order: criterion,
    `appointment_id` equals the reference key, then the closing-review
    check. Marker strings are a write-time check, not this one.
    """
    if not isinstance(entry, dict) or "criterion" not in entry:
        return "appointment %s has no criterion" % key
    try:
        validate_criterion(entry["criterion"], "appointment %s criterion" % key)
    except EngineError as err:
        return err.detail
    if review.get("appointment_id") != key:
        return (
            "fulfilment review appointment_id %r does not match appointment %s"
            % (review.get("appointment_id"), key)
        )
    try:
        _validate_one_review(
            key,
            entry["criterion"],
            review,
            steps_by_segment,
            "fulfilment_review_invalid",
        )
    except EngineError as err:
        return err.detail
    return None


def _fulfilment_findings(paths):
    """Report fulfilled claims that are not backed by a real review.

    An entry with no retroactive review still needs a valid criterion and
    an archived closing review (`fulfilment_without_review:<key>`). A
    review with `retroactive` true clears that finding only when the
    criterion is valid, `appointment_id` is the entry key, and the review
    passes the closing-review check. Any other such review is
    `fulfilment_review_invalid:<key>` and not also
    `fulfilment_without_review`. A string `fulfilled` note is not a claim.
    This does not rewrite appointments.
    """
    if not paths.appointments.is_file():
        return []
    try:
        doc = read_json(paths.appointments)
    except EngineError as err:
        return [
            {
                "kind": "invalid_appointments",
                "path": paths.rel(paths.appointments),
                "detail": err.detail,
            }
        ]
    if not isinstance(doc, dict):
        return [
            {
                "kind": "invalid_appointments",
                "path": paths.rel(paths.appointments),
                "detail": "appointments.json must be an object",
            }
        ]
    entries = doc.get("appointments")
    if not isinstance(entries, list):
        return [
            {
                "kind": "invalid_appointments",
                "path": paths.rel(paths.appointments),
                "detail": "appointments must be a list",
            }
        ]
    reviewed = _archived_review_ids(paths)
    steps = _review_evidence_steps(paths)
    findings = []
    for i, entry in enumerate(entries):
        if not entry_claims_fulfilled(entry):
            continue
        key = appointment_ref_key(entry, i)
        review = _retroactive_review(entry)
        if review is not None:
            detail = _retroactive_review_defect(key, entry, review, steps)
            if detail is not None:
                findings.append(
                    {
                        "kind": "fulfilment_review_invalid:%s" % key,
                        "appointment_id": key,
                        "detail": detail,
                    }
                )
            continue
        missing_criterion = True
        if isinstance(entry, dict) and "criterion" in entry:
            try:
                validate_criterion(entry["criterion"], "criterion")
                missing_criterion = False
            except EngineError:
                missing_criterion = True
        if missing_criterion or key not in reviewed:
            findings.append(
                {
                    "kind": "fulfilment_without_review:%s" % key,
                    "appointment_id": key,
                    "detail": (
                        "appointment %s is fulfilled without a criterion "
                        "or an archived fulfilment review" % key
                    ),
                }
            )
    return findings


def _pipeline_findings(paths, current, archives):
    """Check the pipeline records the engine holds.

    Archived segments that carry a record must have flowed to closed,
    hold a direction, and have closing numbers that match the grains
    the archive itself holds. An open segment holding steps before
    the scripted stage means the steps bypassed the pipeline. A
    segment without a record predates the pipeline and is skipped.
    """
    findings = []
    if not paths.work.is_dir():
        return findings
    by_id = {}
    for arch in archives or []:
        if isinstance(arch, dict) and arch.get("segment_id"):
            by_id[str(arch["segment_id"])] = arch
    current_id = None
    if isinstance(current, dict):
        current_id = current.get("segment_id")
    for work_seg in sorted(p for p in paths.work.iterdir() if p.is_dir()):
        seg_id = work_seg.name
        record = _load_pipeline_record(paths, seg_id)
        if record is None:
            continue
        arch = by_id.get(seg_id)
        if arch is not None:
            if record.get("stage") != "closed":
                findings.append(
                    {
                        "kind": "pipeline_incomplete",
                        "segment_id": seg_id,
                        "detail": "archived segment's pipeline stage is %s, "
                        "not closed" % record.get("stage"),
                    }
                )
            if record.get("rewalk"):
                findings.append(
                    {
                        "kind": "pipeline_incomplete",
                        "segment_id": seg_id,
                        "detail": "archived segment's pipeline record "
                        "still carries a pending rewalk",
                    }
                )
            grains = arch.get("grains") or []
            verification = arch.get("verification") or {}
            if verification.get("grains_executed") != len(grains):
                findings.append(
                    {
                        "kind": "pipeline_verification_mismatch",
                        "segment_id": seg_id,
                        "detail": "archive grains_executed %s != grains held %s"
                        % (verification.get("grains_executed"), len(grains)),
                    }
                )
            if not arch.get("direction"):
                findings.append(
                    {
                        "kind": "pipeline_incomplete",
                        "segment_id": seg_id,
                        "detail": "archived segment holds no direction",
                    }
                )
        elif current_id is not None and str(current_id) == seg_id:
            steps = current.get("steps") or []
            if steps and record.get("stage") not in ("scripted", "closed"):
                findings.append(
                    {
                        "kind": "pipeline_bypass",
                        "segment_id": seg_id,
                        "detail": "open segment holds steps at pipeline stage %s"
                        % record.get("stage"),
                    }
                )
    return findings


def _currents_with_shame_trajectory(paths, current, currents, through_grain=None):
    """Merge per-grain shame start values into a currents map.

    The values come from the segment's filed per-beat shame events,
    computed on the map's own personal shame as starting points.
    With `through_grain` set (a certification in progress), grains
    past it are left alone, values already present for earlier
    grains win (they were frozen at their own certification), and
    the grain being certified is computed fresh — it depends only on
    earlier grains' events, which are already filed. Without a cap
    (close/verify fallback), only missing entries are filled, so a
    frozen value is never overwritten.
    """
    if not isinstance(currents, dict):
        return currents
    fresh = _shame_at_grain_for(paths, current, currents.get("personal"))
    if not fresh and through_grain is None:
        return currents
    merged = {
        subject: dict(per)
        for subject, per in (currents.get("shame_at_grain") or {}).items()
    }
    if through_grain is not None:
        # Freeze the trajectory this certification actually reads,
        # for every subject and every grain up to the one being
        # certified — including the no-events case (base value).
        # Without the frozen entries, a later shame filing would be
        # filled in by close/verify and retroactively move labels
        # and willingness totals already adjudicated (D25-T6).
        for subject, row in (currents.get("personal") or {}).items():
            base = row.get("shame") if isinstance(row, dict) else None
            slot = merged.setdefault(str(subject), {})
            for grain in range(1, through_grain + 1):
                grain_text = str(grain)
                if grain_text in slot and grain < through_grain:
                    continue
                value = (fresh.get(str(subject)) or {}).get(grain_text)
                slot[grain_text] = (
                    value if value is not None
                    else (base if type(base) is int else 0)
                )
    for subject, per in fresh.items():
        slot = merged.setdefault(subject, {})
        for grain_text, value in per.items():
            grain = int(grain_text)
            if through_grain is not None:
                if grain > through_grain:
                    continue
                if grain < through_grain and grain_text in slot:
                    continue
            elif grain_text in slot:
                continue
            slot[grain_text] = value
    out = dict(currents)
    out["shame_at_grain"] = merged
    return out


def _beat_validation_currents(paths, seg_id, participants):
    """The ledger currents a stored beat record is judged against.

    A beat record is certified once, at the segment beats checkpoint,
    against the params state of that moment. That state is frozen next
    to the record (beats_currents.json), and every later validation —
    close and verify — judges the record against the frozen snapshot,
    never against a params state that settlement has since moved: the
    willingness totals are recomputed on each validation, so judging
    by live currents would let a segment's own settlement retroactively
    flip a record that was legal when certified. Records stored before
    the freeze existed carry no snapshot and keep the previous
    behaviour: judged against live currents.

    The frozen map may carry `shame_at_grain` (per-beat shame
    accounting): each grain's shame start values, frozen as the
    grains certified. Entries a snapshot lacks are filled from the
    segment's filed shame events, computed on the snapshot's own
    starting shame; frozen entries are never overwritten.
    """
    frozen_path = paths.beats_currents(seg_id)
    base = None
    if frozen_path.is_file():
        frozen = read_json(frozen_path)
        if isinstance(frozen, dict):
            base = frozen
    if base is None:
        base = _ledger_currents(paths, participants)
    record = None
    open_current = read_json_optional(paths.segment_current)
    if isinstance(open_current, dict) and str(open_current.get("segment_id")) == str(seg_id):
        record = open_current
    if record is None:
        record = _load_segment_record(paths, seg_id, None)
    if record is not None:
        try:
            return _currents_with_shame_trajectory(paths, record, base)
        except EngineError:
            return base
    return base


def _beats_for_close(paths, current):
    """Return beats to archive, or None when the gate does not apply.

    Raises before any close write. Legacy basis.q34_beats is not migrated
    and is not validated. A direction with no adopted tier of
    open|normal|conservative predates the gate, so a missing file there
    leaves close unchanged.
    """
    seg_id = str(current["segment_id"])
    participants = [str(pid) for pid in (current.get("participants") or [])]
    if _effective_segment_class(paths, current) == "multi_daily":
        return None
    beats_path = paths.beats(seg_id)
    if not beats_path.is_file():
        if len(participants) <= 1 or _legacy_q34(paths, current):
            return None
        if adopted_tier_name(current.get("direction")) is None:
            return None
        raise EngineError("beat_record_missing", "segment %s has no beats.json" % seg_id)
    tier = adopted_tier_name(current.get("direction"))
    beats = read_json(beats_path)
    if tier is None:
        raise EngineError(
            "beat_record_invalid",
            "direction.adopted must be open, normal, or conservative",
        )
    validate_beat_records(
        beats,
        participants,
        tier,
        segment_grain_indexes(current),
        currents=_beat_validation_currents(paths, seg_id, participants),
        tendency_options=current.get("tendency_options"),
        segment_id=seg_id,
        abc_ctx=_abc_ctx(paths, current),
        axes_ctx=_axes_ctx(paths, current, include_prior_woke=False),
        absent=presence_mod.absent_candidates(current) or [],
    )
    return beats


def _beat_finding(seg_id, paths, beats_path, err):
    return {
        "kind": err.code,
        "segment_id": str(seg_id),
        "path": paths.rel(beats_path),
        "detail": err.detail,
    }


def _load_segment_record(paths, seg_id, current):
    if isinstance(current, dict) and str(current.get("segment_id")) == str(seg_id):
        return current
    arch = paths.archive_segment(seg_id)
    if arch.is_file():
        obj = read_json_optional(arch)
        if isinstance(obj, dict):
            return obj
    return None


def _day_participants(day, seg_id):
    if not isinstance(day, dict):
        return None
    for seg in day.get("segments") or []:
        if isinstance(seg, dict) and str(seg.get("id")) == str(seg_id):
            parts = seg.get("participants")
            if isinstance(parts, list):
                return parts
    return None


def _beat_record_findings(paths, current, day, only_segments=None):
    """Scan work/*/beats.json only. Legacy basis.q34_beats is not read."""
    findings = []
    if not paths.work.is_dir():
        return findings
    for work_seg in sorted(path for path in paths.work.iterdir() if path.is_dir()):
        if only_segments is not None and work_seg.name not in only_segments:
            continue
        beats_path = work_seg / "beats.json"
        if not beats_path.is_file():
            continue
        seg_id = work_seg.name
        try:
            beats = read_json(beats_path)
        except EngineError as err:
            findings.append(_beat_finding(seg_id, paths, beats_path, err))
            continue
        segment = _load_segment_record(paths, seg_id, current)
        if isinstance(segment, dict) and _effective_segment_class(
            paths, segment
        ) == "multi_daily":
            # Daily segments carry no beat records; an emptied
            # beats.json left by a rewalk regression is not a finding.
            continue
        direction = segment.get("direction") if isinstance(segment, dict) else None
        participants = segment.get("participants") if isinstance(segment, dict) else None
        if not isinstance(direction, dict):
            basis = read_json_optional(paths.work_basis(seg_id))
            if isinstance(basis, dict) and isinstance(basis.get("direction"), dict):
                direction = basis["direction"]
        if not isinstance(participants, list):
            participants = _day_participants(day, seg_id)
        tier = adopted_tier_name(direction)
        try:
            if tier is None:
                raise EngineError(
                    "beat_record_invalid",
                    "direction.adopted must be open, normal, or conservative",
                )
            if not isinstance(participants, list):
                raise EngineError(
                    "beat_record_invalid",
                    "participants for segment %s are unavailable" % seg_id,
                )
            validate_beat_records(
                beats,
                participants,
                tier,
                segment_grain_indexes(segment if isinstance(segment, dict) else {}),
                currents=_beat_validation_currents(paths, seg_id, participants),
                tendency_options=(
                    segment.get("tendency_options")
                    if isinstance(segment, dict)
                    else None
                ),
                segment_id=seg_id,
                abc_ctx=_abc_ctx(
                    paths, segment if isinstance(segment, dict) else None
                ),
                axes_ctx=_axes_ctx(
                    paths,
                    segment if isinstance(segment, dict) else None,
                    for_verify=True,
                    include_prior_woke=False,
                ),
                absent=(
                    presence_mod.absent_candidates(segment) or []
                    if isinstance(segment, dict) else []
                ),
            )
        except EngineError as err:
            findings.append(_beat_finding(seg_id, paths, beats_path, err))
    return findings


def _tendency_options_unused_findings(paths, current, day, only_segments=None):
    """Q34(7) silence audit (2026-12-10): a segment whose direction
    declared tendency options but whose beat records never ran a
    single tendency screening.

    Scoped to new-contract segments only: the marker is any path in
    the segment's beats carrying `extent_ladder` or `mechanism_family`
    (fields that exist only under the 2026-12-10 contract). Stock
    segments predate the marker and are exempt — their silence was
    legal under the contract they were certified under."""
    findings = []
    if not paths.work.is_dir():
        return findings
    for work_seg in sorted(path for path in paths.work.iterdir() if path.is_dir()):
        if only_segments is not None and work_seg.name not in only_segments:
            continue
        beats_path = work_seg / "beats.json"
        if not beats_path.is_file():
            continue
        seg_id = work_seg.name
        try:
            beats = read_json(beats_path)
        except EngineError:
            continue
        if not isinstance(beats, list):
            continue
        new_contract = False
        screened = False
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            if beat.get("tendency_screening"):
                screened = True
            for path in beat.get("paths") or []:
                if isinstance(path, dict) and (
                    path.get("extent_ladder") is not None
                    or path.get("mechanism_family") is not None
                ):
                    new_contract = True
        if not new_contract or screened:
            continue
        segment = _load_segment_record(paths, seg_id, current)
        options = segment.get("tendency_options") if isinstance(segment, dict) else None
        if not options:
            continue
        findings.append(
            {
                "kind": "tendency_options_unused",
                "segment_id": seg_id,
                "path": paths.rel(beats_path),
                "detail": (
                    "direction declared %s tendency option(s) but no "
                    "beat record in this segment ran a tendency "
                    "screening" % len(options)
                ),
            }
        )
    return findings


def _stage_new_personal_state(tx, paths, character):
    """Write params/<id>.json only when that engine file does not yet exist."""
    cid = str(character.get("id") or "")
    if not cid:
        raise EngineError("incomplete_params", "character id missing")
    rel = relpath("params", "%s.json" % cid)
    if paths.params_state(cid).is_file():
        return False
    tx.write_json(rel, initial_personal_state(character))
    return True


def _stage_new_pairs_state(tx, paths, pairs_doc):
    rel = relpath("params", "pairs.json")
    if paths.params_pairs.is_file():
        return False
    tx.write_json(rel, initial_pairs_state(pairs_doc))
    return True


def _load_new_save_characters(srcdir):
    characters = []
    char_dir = srcdir / "characters"
    if not char_dir.is_dir():
        return characters
    for path in sorted(char_dir.glob("*.json")):
        if not path.is_file():
            continue
        rel = relpath("characters", path.name)
        obj = read_json(path)
        validate_imported_json(rel, obj)
        characters.append(obj)
    return characters


def _load_new_save_pairs(srcdir):
    path = srcdir / "pairs.json"
    if not path.is_file():
        return {"pairs": []}
    doc = read_json(path)
    validate_pairs_document(doc)
    return doc


def _load_new_save_world(srcdir, characters):
    path = srcdir / "world.json"
    if path.is_file():
        world = read_json(path)
        validate_imported_json("world.json", world)
        world["version"] = 0
        world["current_segment_id"] = None
        world["unresolved"] = []
        return world
    world = copy.deepcopy(WORLD_SKELETON)
    world["world_time"] = "Day 1"
    world["last_settled_time"] = "Day 1"
    world["characters"] = {}
    for character in characters:
        cid = str(character["id"])
        world["characters"][cid] = {
            "psych": "init",
            "physio": "init",
            "clothing": "init",
            "situation": "init",
        }
    return world


def _load_new_save_day(srcdir):
    path = srcdir / "day.json"
    if path.is_file():
        day = read_json(path)
        validate_imported_json("day.json", day)
        day["version"] = 0
        for seg in day.get("segments") or []:
            if isinstance(seg, dict):
                seg["status"] = "pending"
        return day
    day = copy.deepcopy(DAY_SKELETON)
    day["date"] = "Day 1"
    return day


def _load_new_save_seeds(srcdir):
    path = srcdir / "seeds.json"
    if path.is_file():
        seeds = read_json(path)
        validate_imported_json("seeds.json", seeds)
        return seeds
    return copy.deepcopy(SEEDS_SKELETON)


def _load_new_save_preamble(srcdir):
    for candidate in (srcdir / "rules" / "preamble.txt", srcdir / "preamble.txt"):
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return ""


def _save_has_settled_segment(paths, day, opening_id):
    """True when this save has already settled a segment.

    The segment being opened does not count: open marks it current
    before the drift is booked. Another elapsed or current day row, or
    an archived `segment_*.json`, means the save has lived past its
    first segment. `new-save` leaves both empty.
    """
    opening = "" if opening_id is None else str(opening_id)
    segments = day.get("segments") if isinstance(day, dict) else None
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        if str(seg.get("id")) == opening:
            continue
        if seg.get("status") in ("elapsed", "current"):
            return True
    archive = paths.archive
    if archive.is_dir() and any(archive.glob("segment_*.json")):
        return True
    return False


def _prepare_open_settlement(paths, world, day, current, participants):
    """Book open time-drift when the clock qualifies. Raise before any write.

    `activity_kind`, when present, is copied onto the day row even if the
    clock does not qualify, so the next segment can see the previous
    activity. A value outside the enum is `invalid_activity_kind` and the
    caller does not commit.

    A save with no settled segment yet has not lived the span before
    this segment. Its drift origin is the segment start, and this open
    stores that start string on both world clocks. A later open does
    not write either clock; close advances them.
    """
    kind = normalize_activity_kind(current.get("activity_kind"))
    if kind is not None:
        for seg in day.get("segments") or []:
            if isinstance(seg, dict) and seg.get("id") == current.get("segment_id"):
                seg["activity_kind"] = kind
    first_segment = not _save_has_settled_segment(
        paths, day, current.get("segment_id")
    )
    if first_segment:
        start = current.get("start")
        if isinstance(start, str) and parse_iso8601(start) is not None:
            world["world_time"] = start
            world["last_settled_time"] = start
    instants = settlement_instants(
        world.get("last_settled_time"),
        current.get("start"),
        current.get("end"),
        first_segment=first_segment,
    )
    if instants is None:
        return {}, None, None, 0
    characters = _all_characters(paths)
    personal = _load_personal_states(paths)
    pairs_state = _load_pairs_state(paths)
    threats = _load_threats(paths)
    previous = _previous_activity_kind(day, current.get("segment_id"))
    entering = kind == "sleep" and previous != "sleep"
    plan = settle_open(
        segment_id=str(current["segment_id"]),
        instants=instants,
        end_stamp=str(current.get("end") or ""),
        activity_kind=kind,
        entering_sleep=entering,
        participants=participants,
        characters=characters,
        personal=personal,
        pairs_state=pairs_state,
        threats=threats,
    )
    _validate_settled_states(plan)
    added = _added_ledger_rows(personal, pairs_state, plan)
    return plan["personal"], plan["pairs"], plan["threats"], added


def _prepare_close_settlement(paths, current):
    """Book close event rows, then body shame decay and neglect.

    Shame and neglect use the segment's own span. They are not clipped
    by `last_settled_time`. No facts and a non-positive span settle
    nothing.
    Stimulus facts run the V3 calculator first. Failed claims abort
    the close (`precheck_failed`) and write nothing.
    """
    seg_id = str(current["segment_id"])
    characters = _all_characters(paths)
    threats = _load_threats(paths)
    threat_ids = [
        str(item.get("threat_id"))
        for item in threats
        if item.get("threat_id")
    ]
    facts = []
    claims = []
    facts_path = paths.work_facts(seg_id)
    if facts_path.is_file():
        doc = read_json(facts_path)
        facts = validate_facts_document(
            doc,
            seg_id,
            set(characters),
            threat_ids,
            _registration_context(paths, current),
            pair_constants=_pair_constant_keys(paths),
        participants=current.get("participants"),
        )
        claims = validate_claims(doc.get("claims"), set(characters))
    kind = normalize_activity_kind(current.get("activity_kind"))
    facts, claims, stim_facts = _merge_stimulus(
        paths, current, characters, facts, claims
    )
    facts = _apply_task_supplement(paths, current, facts)
    compute_result = None
    settle_facts = list(facts)
    shame_events = _read_shame_events(paths, current)
    if needs_compute(facts, claims) or shame_events:
        personal_now = _load_personal_states(paths)
        _pv = (current.get("basis") or {}).get("param_version")
        compute_result = compute_sequence(
            facts,
            apply_development(characters, load_progression_store(paths.root),
                              param_version=_pv),
            personal_now,
            claims,
            shame_events=shame_events,
            pairs_state=_pairs_with_insiders(paths),
            grain_windows=_grain_windows(current),
            param_version=_pv,
        )
        if not compute_result["passed"]:
            raise EngineError("precheck_failed", precheck_detail(compute_result))
        # Sleep phenomena must be acknowledged (script installed
        # them; close reconciles the same claims again), and the
        # shame perception gate is re-checked against the merged
        # spans before anything is booked.
        check_phenomena_acks(claims, compute_result.get("phenomena") or [])
        check_shame_perception(
            shame_events, facts, compute_result["spans"], _grain_windows(current)
        )
        settle_facts = list(facts) + list(compute_result.get("derived") or [])
    if compute_result is None and any(
        claim.get("kind") == "phenomena_ack" for claim in claims
    ):
        check_phenomena_acks(claims, [])
    filed_peaks = Counter(
        str(fact.get("subject"))
        for fact in facts
        if fact.get("type") == "peak"
    )
    if filed_peaks and compute_result is None:
        raise EngineError(
            "peak_not_computed",
            "segment %s books peak facts but no stimulus facts were "
            "filed, so no computed trajectory backs them" % seg_id,
        )
    if compute_result is not None:
        derived_peaks = Counter(
            str(item.get("subject"))
            for item in compute_result.get("derived") or []
            if item.get("type") == "peak"
        )
        if filed_peaks != derived_peaks:
            raise EngineError(
                "peak_mismatch",
                "segment %s peak facts %s do not match the computed "
                "trajectory %s"
                % (seg_id, dict(filed_peaks), dict(derived_peaks)),
            )
        if derived_peaks:
            # A filed peak is booked through its derived counterpart,
            # in place, so ledger order keeps the filing order.
            pool = {}
            for item in compute_result.get("derived") or []:
                if item.get("type") == "peak":
                    pool.setdefault(str(item.get("subject")), []).append(item)
            substituted = []
            for fact in facts:
                if fact.get("type") == "peak" and pool.get(
                    str(fact.get("subject"))
                ):
                    substituted.append(pool[str(fact.get("subject"))].pop(0))
                else:
                    substituted.append(fact)
            settle_facts = substituted + [
                item
                for item in compute_result.get("derived") or []
                if item.get("type") != "peak"
            ]
    progression_write = _progression_booking(
        paths, current, settle_facts, shame_events, characters
    )
    if not settle_facts and body_seconds(current.get("start"), current.get("end")) <= 0:
        return {}, None, None, [], 0, compute_result, progression_write
    personal = _load_personal_states(paths)
    pairs_state = _load_pairs_state(paths)
    plan = settle_close(
        segment_id=seg_id,
        start=current.get("start"),
        end=current.get("end"),
        end_stamp=str(current.get("end") or ""),
        activity_kind=kind,
        participants=[str(pid) for pid in (current.get("participants") or [])],
        facts=settle_facts,
        prior_facts=_load_prior_facts(paths),
        characters=characters,
        personal=personal,
        pairs_state=pairs_state,
        threats=threats,
        shame_from_compute=set((compute_result or {}).get("shame") or {}),
    )
    stamp = str(current.get("end") or "close")
    if compute_result:
        for rec in compute_result.get("records") or []:
            cid = rec["character_id"]
            state = plan["personal"].get(cid)
            if state is None:
                if cid not in personal:
                    raise EngineError("invalid_fact", "no param state for %s" % cid)
                state = copy.deepcopy(personal[cid])
            payload = {
                "character_id": cid,
                "parameter": rec["parameter"],
                "delta": rec["delta"],
                "formula": rec["formula"],
                "fact_ref": "facts/%s/%s" % (seg_id, rec["stimulus_id"]),
                "timestamp": stamp,
            }
            plan["personal"][cid] = apply_personal_record(
                state, payload, timestamp=stamp
            )
    _validate_settled_states(plan)
    added = _added_ledger_rows(personal, pairs_state, plan)
    return plan["personal"], plan["pairs"], plan["threats"], settle_facts, added, compute_result, progression_write


def _read_stimulus_doc(paths, current, characters):
    """Validated (facts, claims) from the generation-time stimulus file.

    Returns ([], []) when no stimulus document was filed. The file
    holds only `stimulus` facts plus claims; anything else is
    `invalid_fact`.
    """
    seg_id = str(current["segment_id"])
    if _effective_segment_class(paths, current) == "multi_daily":
        # Daily segments book no stimulus; a document left by a
        # pre-rewalk escalated incarnation must not leak into booking.
        return [], []
    stim_path = paths.work_stimulus(seg_id)
    if not stim_path.is_file():
        return [], []
    doc = read_json(stim_path)
    threats = _load_threats(paths)
    threat_ids = [
        str(item.get("threat_id"))
        for item in threats
        if item.get("threat_id")
    ]
    facts = validate_facts_document(
        doc,
        seg_id,
        set(characters),
        threat_ids,
        _registration_context(paths, current),
        pair_constants=_pair_constant_keys(paths),
        participants=current.get("participants"),
    )
    for fact in facts:
        if fact.get("type") != "stimulus":
            raise EngineError(
                "invalid_fact",
                "stimulus document for %s holds a %s fact"
                % (seg_id, fact.get("type")),
            )
    claims = validate_claims(doc.get("claims"), set(characters))
    return facts, claims


def _merge_stimulus(paths, current, characters, facts, claims):
    """Union settlement facts/claims with the stimulus document's."""
    stim_facts, stim_claims = _read_stimulus_doc(paths, current, characters)
    if not stim_facts and not stim_claims:
        return facts, claims, stim_facts
    fact_ids = {str(fact.get("id")) for fact in facts}
    for fact in stim_facts:
        if str(fact.get("id")) in fact_ids:
            raise EngineError(
                "invalid_fact",
                "fact id %s appears in both the facts and stimulus documents"
                % fact.get("id"),
            )
    claim_ids = {str(claim.get("id")) for claim in claims}
    for claim in stim_claims:
        if str(claim.get("id")) in claim_ids:
            raise EngineError(
                "invalid_claim",
                "claim id %s appears in both the facts and stimulus documents"
                % claim.get("id"),
            )
    return list(facts) + stim_facts, list(claims) + stim_claims, stim_facts


def _read_shame_events(paths, current):
    """Validated per-beat shame declarations from the stimulus document.

    Returns [] when no stimulus document is filed or it declares no
    shame events. The stored document is re-validated on every read,
    exactly like its facts.
    """
    seg_id = str(current["segment_id"])
    if _effective_segment_class(paths, current) == "multi_daily":
        return []
    stim_path = paths.work_stimulus(seg_id)
    if not stim_path.is_file():
        return []
    doc = read_json(stim_path)
    if not isinstance(doc, dict) or "shame_events" not in doc:
        return []
    characters = _all_characters(paths)
    events = validate_shame_events(
        doc.get("shame_events"),
        set(characters),
        participants=current.get("participants"),
    )
    # v1.87: a shame event citing a landed coordinate must name the
    # behavior item the coordinate's tags derive — the executor
    # reports perception, the program derives the act.
    table, _sha = abc_mod.load_table(paths.root)
    if table is not None:
        for event in events:
            coord = event.get("coordinate")
            if coord is None:
                continue
            abc_mod.validate_coordinate(table, coord, "shame coordinate")
            derived = abc_mod.shame_act_for(table, coord)
            if derived is not None and derived not in (event.get("acts") or []):
                raise EngineError(
                    "abc_coordinate_invalid",
                    "shame event %s acts %s do not carry the act %s "
                    "derived from coordinate %s"
                    % (event.get("id"), event.get("acts"), derived, coord),
                )
    # v1.89: same derivation for an S rung citation.
    axis_s_table, _axis_s_sha = ss_mod.load_axis_s_table(paths.root)
    if axis_s_table is not None:
        for event in events:
            if event.get("s_rung") is None:
                continue
            rung = ss_mod.parse_rung(
                event["s_rung"], "S", ss_mod.axis_s_max(axis_s_table) or 999, "shame s_rung"
            )
            derived = ss_mod.shame_act_for_s(axis_s_table, rung)
            if derived is not None and derived not in (event.get("acts") or []):
                raise EngineError(
                    "axis_s_shame_act_mismatch",
                    "shame event %s acts %s do not carry the act %s "
                    "derived from s_rung S%s"
                    % (event.get("id"), event.get("acts"), derived, rung),
                )
    # Dormant perception gate: a shame event for a grain whose
    # certified beat carries a dormant-track landing by the same
    # actor cannot claim perceived=true.
    beats = read_json_optional(paths.beats(seg_id))
    if isinstance(beats, list):
        dormant_beats = {}
        woke_grain = None
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            z_rung = beat.get("z_rung")
            if isinstance(z_rung, dict) and z_rung.get("actor"):
                dormant_beats[beat.get("grain")] = str(z_rung["actor"])
            if beat.get("woke_at_beat") is not None and woke_grain is None:
                woke_grain = beat["woke_at_beat"]
        for event in events:
            if event.get("perceived") is not True:
                continue
            grain = event.get("grain")
            if dormant_beats.get(grain) != str(event.get("actor")):
                continue
            if woke_grain is None or grain <= woke_grain:
                raise EngineError(
                    "shame_event_unperceived",
                    "shame event %s declares perceived=true for grain %s, "
                    "but that beat is a dormant-track landing by %s (woke_at_beat=%s)"
                    % (event.get("id"), grain, event.get("actor"), woke_grain),
                )
    return events


def _grain_windows(current):
    """[(grain, start_min, end_min)] offsets from the segment start.

    Built on `_grain_spans` (the pipeline's own grain-window map).
    Returns None when the segment record carries no usable grain
    table (legacy segments) — callers then fall back to
    segment-start values throughout.
    """
    seg_start = parse_iso8601(current.get("start"))
    if seg_start is None:
        return None
    spans = _grain_spans(current)
    if not spans:
        return None
    windows = []
    for index in sorted(spans):
        begin, end = spans[index]
        windows.append(
            (
                index,
                (begin - seg_start).total_seconds() / 60.0,
                (end - seg_start).total_seconds() / 60.0,
            )
        )
    return windows or None


def _shame_at_grain_for(paths, current, base_personal):
    """{subject: {grain: shame at grain start}} from the filed events.

    `base_personal` is a currents-style personal map (pid → row); its
    shame values are the trajectory's starting points. Returns {}
    when the segment declares no shame events.
    """
    events = _read_shame_events(paths, current)
    if not events:
        return {}
    start_values = {}
    for pid, row in (base_personal or {}).items():
        value = row.get("shame") if isinstance(row, dict) else None
        start_values[str(pid)] = value if type(value) is int else 0
    pairs_state = _pairs_with_insiders(paths)
    return shame_at_grain_map(
        events,
        start_values,
        pairs_state,
        grains=tuple(segment_grain_indexes(current)),
        legacy=(current.get("basis") or {}).get("param_version") not in ("2.1", "2.2"),
    )


def _load_progression(paths):
    return load_progression_store(paths.root)


def _progression_section_for(paths, current):
    """Progression block for direction-input and derivation packs."""
    table, _sha = abc_mod.load_table(paths.root)
    return progression_section(
        _load_progression(paths),
        current,
        current.get("participants"),
        _protagonist_id(current),
        table=table,
    )


def _progression_bands_for(paths, seg_id):
    """Actor → effective band, from the segment's frozen direction
    input pack (work/<seg>/direction_inputs.json progression.pairs).

    The extent descent's floor source (Q38(4)/Q40): the pack is the
    record the direction stage actually judged from, so the floor
    uses the bands as they stood when the segment was directed. A
    missing pack or pair row yields no band for that actor — the
    descent then runs without a floor."""
    pack = read_json_optional(paths.root / "work" / seg_id / "direction_inputs.json")
    if not isinstance(pack, dict):
        return {}
    progression = pack.get("progression")
    if not isinstance(progression, dict):
        return {}
    pairs = progression.get("pairs")
    if not isinstance(pairs, dict):
        return {}
    bands = {}
    for pid, row in pairs.items():
        if isinstance(row, dict):
            band = row.get("effective_band")
            if isinstance(band, int) and not isinstance(band, bool):
                bands[str(pid)] = band
    return bands


def _progression_booking(paths, current, settle_facts, shame_events, characters):
    """The progression store after booking this segment, or None.

    Settlement-time booking (user ruling 2026-11-30): pair bands and
    sensitivity development are computed by the program from the
    segment's landed shame events and stimulus facts. Idempotent —
    a segment already in `processed_segments` books nothing, and
    None tells the caller not to rewrite the file.
    """
    store = _load_progression(paths)
    seg_id = str(current["segment_id"])
    if seg_id in store["processed_segments"]:
        return None
    start = current.get("start")
    axis_s_landings, axis_z_landings, _woke, _z_actors = _beat_axis_landings(
        paths, seg_id
    )
    scene_landings = None
    scene_initials = None
    pool_actors = []
    _scene_pools = config_mod.load_config(paths.root).get("scene_coordinate_pools") or []
    for record in ignition_mod.fired_records(current):
        if str(record.get("pool")) in _scene_pools:
            pool_actors = ignition_mod.record_actors(record)
            break
    if pool_actors:
        landed = _abc_landed_by_actor(paths, seg_id)
        scene_landings = {
            "pool": {
                actor: landed.get(actor) or [] for actor in pool_actors
            }
        }
        abc_table, _sha = abc_mod.load_table(paths.root)
        if abc_table is not None:
            scene_initials = {
                "pool": {
                    actor: {
                        a: ss_mod.pool_coord_for(store, abc_table, actor, a)
                        for a in ("A2", "A3")
                    }
                    for actor in pool_actors
                }
            }
    return apply_progression_segment(
        store,
        segment_id=seg_id,
        scene_class=classify_scene(current),
        date=str(start)[:10] if isinstance(start, str) and start else None,
        shame_events=shame_events,
        stimulus_facts=settle_facts,
        settlement_facts=settle_facts,
        characters=characters,
        landed_coordinates=_abc_landed_by_actor(paths, seg_id),
        axis_s_landings=axis_s_landings,
        axis_z_landings=axis_z_landings,
        scene_landings=scene_landings,
        scene_initials=scene_initials,
    )


def _compute_open_segment(paths, current):
    characters = _all_characters(paths)
    facts, claims = _load_open_fact_doc(paths, current, characters)
    personal = _load_personal_states(paths)
    _pv = (current.get("basis") or {}).get("param_version")
    return compute_sequence(
        facts,
        apply_development(characters, _load_progression(paths),
                          param_version=_pv),
        personal,
        claims,
        shame_events=_read_shame_events(paths, current),
        pairs_state=_pairs_with_insiders(paths),
        grain_windows=_grain_windows(current),
        param_version=_pv,
    )


def _load_open_fact_doc(paths, current, characters):
    seg_id = str(current["segment_id"])
    facts_path = paths.work_facts(seg_id)
    if not facts_path.is_file():
        stim_facts, stim_claims = _read_stimulus_doc(paths, current, characters)
        return stim_facts, stim_claims
    doc = read_json(facts_path)
    threats = _load_threats(paths)
    threat_ids = [
        str(item.get("threat_id"))
        for item in threats
        if item.get("threat_id")
    ]
    facts = validate_facts_document(
        doc,
        seg_id,
        set(characters),
        threat_ids,
        _registration_context(paths, current),
        pair_constants=_pair_constant_keys(paths),
        participants=current.get("participants"),
    )
    claims = validate_claims(doc.get("claims"), set(characters))
    facts, claims, _stim = _merge_stimulus(paths, current, characters, facts, claims)
    return facts, claims


def _compute_document(seg_id, result):
    return {
        "owned_by": "engine",
        "segment_id": seg_id,
        "passed": result.get("passed"),
        "events": list(result.get("events") or []),
        "spans": list(result.get("spans") or []),
        "derived": list(result.get("derived") or []),
        "phenomena": list(result.get("phenomena") or []),
        "claims": list(result.get("claims") or []),
        "findings": list(result.get("findings") or []),
        "finals": result.get("finals") or {},
        "shame": result.get("shame") or {},
    }


def _compute_payload(seg_id, result):
    return {
        "segment_id": seg_id,
        "passed": result.get("passed"),
        "events": list(result.get("events") or []),
        "findings": list(result.get("findings") or []),
        "derived": list(result.get("derived") or []),
        "phenomena": list(result.get("phenomena") or []),
        "claims": list(result.get("claims") or []),
        "shame": result.get("shame") or {},
    }


def _validate_settled_states(plan):
    for cid, state in (plan.get("personal") or {}).items():
        validate_personal_state(state, character_id=cid)
    if plan.get("pairs") is not None:
        validate_pairs_state(plan["pairs"])


def _added_ledger_rows(personal_before, pairs_before, plan):
    added = 0
    for cid, state in (plan.get("personal") or {}).items():
        old = personal_before.get(cid) or {}
        added += len(state.get("ledger") or []) - len(old.get("ledger") or [])
    if plan.get("pairs") is not None:
        old_len = len((pairs_before or {}).get("ledger") or [])
        added += len(plan["pairs"].get("ledger") or []) - old_len
    return added


def _stage_settlement(tx, personal_writes, pairs_write, threats_write):
    for cid, state in (personal_writes or {}).items():
        tx.write_json(relpath("params", "%s.json" % cid), state)
    if pairs_write is not None:
        tx.write_json(relpath("params", "pairs.json"), pairs_write)
    if threats_write is not None:
        tx.write_json(
            relpath("params", "settlement", "threats.json"),
            {"owned_by": "engine", "threats": threats_write},
        )


def _stage_fact_log(tx, paths, seg_id, fact_log):
    existing = read_json_optional(paths.settlement_facts)
    facts = []
    if isinstance(existing, dict) and isinstance(existing.get("facts"), list):
        facts = list(existing["facts"])
    for fact in fact_log:
        item = dict(fact)
        item["segment_id"] = str(seg_id)
        facts.append(item)
    tx.write_json(
        relpath("params", "settlement", "facts.json"),
        {"owned_by": "engine", "facts": facts},
    )


def _load_personal_states(paths):
    found = {}
    folder = paths.params_dir
    if not folder.is_dir():
        return found
    for spath in sorted(folder.glob("*.json")):
        if not spath.is_file() or spath.name == "pairs.json":
            continue
        state = read_json(spath)
        if isinstance(state, dict):
            found[spath.stem] = state
    return found


def _load_pairs_state(paths):
    if not paths.params_pairs.is_file():
        return None
    state = read_json(paths.params_pairs)
    if not isinstance(state, dict):
        return None
    return state


def _pairs_with_insiders(paths):
    """Pairs state plus the insiders registry (v2.1 shame insider)."""
    state = _load_pairs_state(paths) or {}
    state = dict(state)
    try:
        state["insiders"] = abc_mod.load_insiders(paths.root)
    except Exception:
        state["insiders"] = []
    return state


def _ordered_ids(participants):
    out = []
    if not isinstance(participants, list):
        return out
    for pid in participants:
        cid = str(pid)
        if cid not in out:
            out.append(cid)
    return out


def _ledger_currents(paths, participants):
    ids = _ordered_ids(participants)
    return currents_from_states(ids, _load_personal_states(paths), _load_pairs_state(paths))


def _direction_params_section(paths, participants):
    """Current values, active bands, and modifiers for each participant.

    Ordered pairs among the participants are included even when the cell
    was never stored. A missing cell is 0 and `established` is false.
    A participant with no state file has `current` null, not a invented 0.
    """
    ids = _ordered_ids(participants)
    states = _load_personal_states(paths)
    pairs_state = _load_pairs_state(paths)
    currents = currents_from_states(ids, states, pairs_state)
    characters = []
    for cid in ids:
        state = states.get(cid)
        current = state.get("current") if isinstance(state, dict) else None
        present = isinstance(current, dict)
        if present:
            row_current = {name: currents["personal"][cid][name] for name in currents["personal"][cid]}
            profile = effect_profile(row_current)
            characters.append(
                {
                    "id": cid,
                    "state_present": True,
                    "current": row_current,
                    "bands": profile["bands"],
                    "rollup": profile["rollup"],
                }
            )
        else:
            characters.append(
                {
                    "id": cid,
                    "state_present": False,
                    "current": None,
                    "bands": [],
                    "rollup": None,
                }
            )
    pair_rows = []
    for src in ids:
        for dst in ids:
            if src == dst:
                continue
            cell = pair_cell(currents, src, dst)
            established = cell is not None
            if cell is None:
                cell = {"obedience": 0, "intimacy": 0, "suspicion": 0}
            else:
                cell = {
                    "obedience": cell.get("obedience", 0),
                    "intimacy": cell.get("intimacy", 0),
                    "suspicion": cell.get("suspicion", 0),
                }
            pair_rows.append(
                {
                    "from": src,
                    "to": dst,
                    "established": established,
                    "current": cell,
                    "bands": pair_bands(cell["intimacy"], cell["suspicion"]),
                }
            )
    return {"characters": characters, "pairs": pair_rows}


def _load_threats(paths):
    doc = read_json_optional(paths.settlement_threats)
    if not isinstance(doc, dict):
        return []
    threats = doc.get("threats")
    if not isinstance(threats, list):
        return []
    return [item for item in threats if isinstance(item, dict)]


def _load_prior_facts(paths):
    doc = read_json_optional(paths.settlement_facts)
    if not isinstance(doc, dict):
        return []
    facts = doc.get("facts")
    if not isinstance(facts, list):
        return []
    return [item for item in facts if isinstance(item, dict)]


def _previous_activity_kind(day, segment_id):
    """Activity enum of the day-list entry before `segment_id`, if any."""
    prev = None
    for seg in (day or {}).get("segments") or []:
        if not isinstance(seg, dict):
            continue
        if seg.get("id") == segment_id:
            if isinstance(prev, dict):
                return prev.get("activity_kind")
            return None
        prev = seg
    return None


def _settlement_index(paths, world, day, current, archives):
    """Ids a settlement `fact_ref` or a registration citation can name."""
    day_ids = set()
    for seg in (day or {}).get("segments") or []:
        if isinstance(seg, dict) and seg.get("id"):
            day_ids.add(str(seg["id"]))
    current_id = None
    if isinstance(current, dict) and current.get("segment_id"):
        current_id = str(current["segment_id"])
    elif isinstance(world, dict) and world.get("current_segment_id"):
        current_id = str(world["current_segment_id"])
    archive_ids = set()
    fact_keys = set()
    for _path, arch in archives or []:
        if not isinstance(arch, dict):
            continue
        sid = arch.get("segment_id")
        if not sid:
            continue
        archive_ids.add(str(sid))
        for fact in arch.get("facts") or []:
            if isinstance(fact, dict) and fact.get("id"):
                fact_keys.add((str(sid), str(fact["id"])))
    try:
        doc = read_json_optional(paths.settlement_facts)
    except EngineError:
        doc = None
    if isinstance(doc, dict):
        for fact in doc.get("facts") or []:
            if isinstance(fact, dict) and fact.get("id") and fact.get("segment_id"):
                fact_keys.add((str(fact["segment_id"]), str(fact["id"])))
    if paths.work.is_dir():
        for work_seg in paths.work.iterdir():
            fpath = work_seg / "facts.json"
            if fpath.is_file():
                try:
                    stored = read_json(fpath)
                except EngineError:
                    stored = None
                if isinstance(stored, dict):
                    sid = stored.get("segment_id") or work_seg.name
                    for fact in stored.get("facts") or []:
                        if isinstance(fact, dict) and fact.get("id"):
                            fact_keys.add((str(sid), str(fact["id"])))
            # Per-beat shame rows booked at close carry fact_refs to
            # the shame event ids declared in the stimulus document;
            # those ids resolve against the filed document, exactly
            # like the facts document above.
            spath = work_seg / "stimulus.json"
            if spath.is_file():
                try:
                    stored = read_json(spath)
                except EngineError:
                    stored = None
                if isinstance(stored, dict):
                    sid = stored.get("segment_id") or work_seg.name
                    for event in stored.get("shame_events") or []:
                        if isinstance(event, dict) and event.get("id"):
                            fact_keys.add((str(sid), str(event["id"])))
    threat_ids = set()
    try:
        for item in _load_threats(paths):
            if item.get("threat_id"):
                threat_ids.add(str(item["threat_id"]))
    except EngineError:
        pass
    cycle_ids = set()
    if paths.characters.is_dir():
        for cpath in paths.characters.glob("*.json"):
            if not cpath.is_file():
                continue
            try:
                character = read_json(cpath)
            except EngineError:
                continue
            if not isinstance(character, dict):
                continue
            params = character.get("params")
            if isinstance(params, dict) and type(params.get("cycle")) is int:
                cid = character.get("id") or cpath.stem
                cycle_ids.add(str(cid))
    return {
        "day_ids": day_ids,
        "current_id": current_id,
        "archive_ids": archive_ids,
        "fact_keys": fact_keys,
        "threat_ids": threat_ids,
        "cycle_ids": cycle_ids,
    }


def _registration_context(paths, current):
    """Present roster and ref index for an anomaly registration write."""
    world = read_json_optional(paths.world) or {}
    day = read_json_optional(paths.day) or {}
    archives = []
    if paths.archive.is_dir():
        for path in sorted(paths.archive.glob("segment_*.json")):
            if not path.is_file():
                continue
            try:
                archives.append((path, read_json(path)))
            except EngineError:
                continue
    characters = _all_characters(paths)
    seg_id = ""
    if isinstance(current, dict) and current.get("segment_id"):
        seg_id = str(current["segment_id"])
    ledgers = {}
    for cid in characters:
        ledgers[cid] = _compartment_sources(paths, seg_id, cid)
    return {
        "present": present_roster(current),
        "characters": characters,
        "ledger_sources": ledgers,
        "index": _settlement_index(paths, world, day, current, archives),
    }


def _compartment_sources(paths, segment_id, character_id):
    """`source` strings on one witness's compartment ledger."""
    sources = set()
    if not segment_id:
        return sources
    cpath = paths.compartment(segment_id, character_id)
    if not cpath.is_file():
        return sources
    try:
        comp = read_json(cpath)
    except EngineError:
        return sources
    if not isinstance(comp, dict):
        return sources
    for item in comp.get("ledger") or []:
        if isinstance(item, dict) and isinstance(item.get("source"), str) and item["source"]:
            sources.add(item["source"])
    return sources


def _settlement_ref_findings(paths, world, day, current, archives):
    """Flag settlement fact_refs that do not point at a persisted record.

    Init refs and hand-written refs are not settlement refs. Unreadable
    files are skipped; other findings already cover them.
    """
    findings = []
    index = _settlement_index(paths, world, day, current, archives)
    day_ids = index["day_ids"]
    current_id = index["current_id"]
    archive_ids = index["archive_ids"]
    fact_keys = index["fact_keys"]
    threat_ids = index["threat_ids"]
    cycle_ids = index["cycle_ids"]

    def flag(rows, owner):
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            ref = row.get("fact_ref")
            if fact_ref_kind(ref) != "check":
                continue
            if fact_ref_resolves(
                ref, day_ids, current_id, archive_ids, fact_keys, threat_ids, cycle_ids
            ):
                continue
            findings.append(
                {
                    "kind": "fact_ref_unresolvable:%s" % owner,
                    "detail": ref,
                }
            )

    if paths.params_dir.is_dir():
        for spath in sorted(paths.params_dir.glob("*.json")):
            if not spath.is_file() or spath.name == "pairs.json":
                continue
            try:
                state = read_json(spath)
            except EngineError:
                continue
            if not isinstance(state, dict):
                continue
            owner = str(state.get("character_id") or spath.stem)
            flag(state.get("ledger"), owner)
        if paths.params_pairs.is_file():
            try:
                state = read_json(paths.params_pairs)
            except EngineError:
                state = None
            if isinstance(state, dict):
                flag(state.get("ledger"), "pairs")
    return findings


def _anomaly_registration_findings(paths, world, day, current, archives):
    """Check anomaly registrations on new-format archives.

    An archive with no `anomaly_registration` fact is old format and
    is not scanned. The open segment is not scanned. Presence was a
    write check. Here the entry must still name a witness, a vocabulary
    tag, and a fact reference that resolves.
    """
    findings = []
    index = _settlement_index(paths, world, day, current, archives)
    characters = _all_characters(paths)
    for path, arch in archives or []:
        if not isinstance(arch, dict):
            continue
        facts = arch.get("facts")
        if not isinstance(facts, list):
            continue
        rows = [
            (i, fact)
            for i, fact in enumerate(facts)
            if isinstance(fact, dict) and fact.get("type") == "anomaly_registration"
        ]
        if not rows:
            continue
        seg_id = _archive_segment_id(path, arch)
        for index_in_file, fact in rows:
            fid = fact.get("id")
            if not isinstance(fid, str) or not fid.strip():
                fid = str(index_in_file)
            tag = fact.get("tag")
            if tag not in ANOMALY_TAGS:
                label = tag if isinstance(tag, str) and tag.strip() else fid
                findings.append(
                    {
                        "kind": "anomaly_tag_unknown:%s:%s" % (seg_id, label),
                        "segment_id": seg_id,
                        "detail": "tag %s is not in the anomaly vocabulary" % (
                            tag if isinstance(tag, str) else ""
                        ),
                    }
                )
            witness = fact.get("witness")
            if not isinstance(witness, str) or not witness.strip():
                findings.append(
                    {
                        "kind": "anomaly_witness_missing:%s:%s" % (seg_id, fid),
                        "segment_id": seg_id,
                        "detail": "registration %s has no witness" % fid,
                    }
                )
                witness_id = None
            else:
                witness_id = witness.strip()
            ref = fact.get("fact_ref")
            character = characters.get(witness_id) if witness_id else None
            ledgers = set()
            if witness_id:
                ledgers = _compartment_sources(paths, seg_id, witness_id)
            if not anomaly_ref_resolves(
                ref,
                character,
                ledgers,
                index["day_ids"],
                index["current_id"],
                index["archive_ids"],
                index["fact_keys"],
                index["threat_ids"],
                index["cycle_ids"],
            ):
                findings.append(
                    {
                        "kind": "anomaly_ref_unresolvable:%s:%s" % (seg_id, fid),
                        "segment_id": seg_id,
                        "detail": ref if isinstance(ref, str) else "",
                    }
                )
    return findings


def _params_findings(paths):
    findings = []
    if paths.characters.is_dir():
        for cpath in sorted(paths.characters.glob("*.json")):
            if not cpath.is_file():
                continue
            cid = cpath.stem
            try:
                character = read_json(cpath)
            except EngineError as err:
                findings.append(
                    {
                        "kind": "invalid_json",
                        "character_id": cid,
                        "detail": err.detail,
                    }
                )
                continue
            if not isinstance(character, dict) or "params" not in character:
                continue
            try:
                validate_character_params(
                    character, what="characters/%s.json" % cid
                )
            except EngineError as err:
                findings.append(
                    {
                        "kind": "incomplete_params:%s" % cid,
                        "character_id": cid,
                        "detail": err.detail,
                    }
                )
                continue
            if not paths.params_state(cid).is_file():
                findings.append(
                    {
                        "kind": "params_state_missing:%s" % cid,
                        "character_id": cid,
                        "detail": "engine param state missing for %s" % cid,
                    }
                )
    if paths.params_dir.is_dir():
        for spath in sorted(paths.params_dir.glob("*.json")):
            if not spath.is_file():
                continue
            if spath.name == "pairs.json":
                try:
                    validate_pairs_state(read_json(spath))
                except EngineError as err:
                    findings.append(
                        {
                            "kind": err.code,
                            "detail": err.detail,
                        }
                    )
                continue
            cid = spath.stem
            try:
                validate_personal_state(read_json(spath), character_id=cid)
            except EngineError as err:
                kind = err.code
                if ":%s" % cid not in kind:
                    kind = "%s:%s" % (kind, cid)
                findings.append(
                    {
                        "kind": kind,
                        "character_id": cid,
                        "detail": err.detail,
                    }
                )
    return findings


def _require_datadir(paths):
    if not paths.world.is_file():
        raise EngineError("missing_file", "world.json not found; run init")


def _assert_inside(root, rel):
    dest = (root / rel).resolve()
    try:
        dest.relative_to(root.resolve())
    except ValueError:
        raise EngineError("invalid_mapping", "destination escapes datadir: %s" % rel)


def _segment_default(field):
    if field in ("participants", "grains", "steps"):
        return []
    if field in (
        "basis",
        "direction",
        "state_audit",
        "seed_screening",
        "segment_end_sync",
        "verification",
    ):
        return {}
    if field == "status":
        return "pending"
    return ""


def _find_day_segment(day, seg_id):
    for seg in day.get("segments") or []:
        if seg.get("id") == seg_id:
            return seg
    return None


def _seed_compartment(character):
    ledger = []
    profile = character.get("profile") or {}
    if isinstance(profile, dict):
        for name, text in profile.items():
            ledger.append({"source": "profile.%s" % name, "text": text})
    if "psych_state" in character:
        ledger.append({"source": "psych_state", "text": character.get("psych_state")})
    relations = character.get("relations") or {}
    if isinstance(relations, dict):
        for other_id, text in relations.items():
            ledger.append({"source": "relations.%s" % other_id, "text": text})
    # v1.80: the character's history no longer seeds the ledger. It
    # reaches derivations only through the package seats (record
    # store), never as a wholesale dump.
    return {"ledger": ledger, "drives": [], "frozen_beats": []}


def _load_current(paths):
    _require_datadir(paths)
    if not paths.segment_current.is_file():
        raise EngineError("no_open_segment", "no open segment")
    current = read_json(paths.segment_current)
    require_object(current, "segment_current", code="invalid_segment")
    if not current.get("segment_id"):
        raise EngineError("invalid_segment", "segment_current missing segment_id")
    return current


def _parse_executor_pairs(executor_pairs):
    """Group `--executors POOL=id1,id2` into (pool_id, [ids]) in order.

    A repeated pool appends. Empty tokens are refused here so the gate
    codes stay reserved for set-direction and close.
    """
    grouped = {}
    order = []
    for pair in executor_pairs or []:
        if not isinstance(pair, str) or "=" not in pair:
            raise EngineError(
                "invalid_selection",
                "expected pool_id=id1,id2, got %s" % pair,
            )
        pool_id, raw = pair.split("=", 1)
        pool_id = pool_id.strip()
        if not pool_id:
            raise EngineError("invalid_selection", "empty pool id in --executors")
        ids = [part.strip() for part in raw.split(",")]
        if not ids or any(not item for item in ids):
            raise EngineError(
                "invalid_selection",
                "executor ids for pool %s must be non-empty" % pool_id,
            )
        if pool_id not in grouped:
            order.append(pool_id)
            grouped[pool_id] = []
        grouped[pool_id].extend(ids)
    return [(pool_id, grouped[pool_id]) for pool_id in order]


def _pool_lists(screening):
    """Pool rows from a screening object, or from a bare list of rows."""
    if isinstance(screening, dict) and isinstance(screening.get("pools"), list):
        return [screening["pools"]]
    if isinstance(screening, list):
        return [screening]
    return []


def _segment_pool_lists(segment):
    """Pool lists the gate and verify share.

    The engine stores screening on the segment as `seed_screening`.
    Close copies that object onto the archive. `basis.seed_screening`
    is the same record when a writer nested it there instead.
    """
    if not isinstance(segment, dict):
        return []
    found = []
    found.extend(_pool_lists(segment.get("seed_screening")))
    basis = segment.get("basis")
    if isinstance(basis, dict):
        found.extend(_pool_lists(basis.get("seed_screening")))
    return found


def _fired_selected_seed_id(rec):
    """Entry id when this pool row fired and has a selected seed.

    Anything else is outside the gate: an unfired pool, a fired pool
    with no selection, or a row that is not an object.
    """
    if not isinstance(rec, dict) or rec.get("fired") is not True:
        return None
    selected = rec.get("selected")
    if not isinstance(selected, str) or not selected.strip():
        return None
    return selected.strip()


def _executor_ids_for_gate(rec):
    """The executor id list, or None when the field is missing or unusable.

    None is `seed_executor_missing`. A usable value is a non-empty list
    of non-empty strings, returned stripped, in order.
    """
    if not isinstance(rec, dict) or "executor_ids" not in rec:
        return None
    value = rec.get("executor_ids")
    if not isinstance(value, list) or len(value) == 0:
        return None
    ids = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            return None
        ids.append(item.strip())
    return ids


def _executor_is_filed(paths, char_id):
    try:
        path = paths.character(char_id)
    except EngineError:
        return False
    return path.is_file()


def _segment_participant_ids(segment):
    raw = segment.get("participants") if isinstance(segment, dict) else None
    if not isinstance(raw, list):
        return []
    return [item.strip() for item in raw if isinstance(item, str) and item.strip()]


def _enforce_seed_executor_gate(current, paths):
    """Refuse a fired and selected seed whose executors are not on stage.

    One error, the first in pool order. Missing or empty `executor_ids`
    is reported before an unfiled id, and an unfiled id before an id
    that is not a participant. Pools that did not fire, and fired pools
    with no selection, are not checked.
    """
    participants = _segment_participant_ids(current)
    for pools in _segment_pool_lists(current):
        for rec in pools:
            seed_id = _fired_selected_seed_id(rec)
            if seed_id is None:
                continue
            ids = _executor_ids_for_gate(rec)
            if ids is None:
                raise EngineError(
                    "seed_executor_missing:%s" % seed_id,
                    "fired seed %s has no executor_ids" % seed_id,
                )
            for cid in ids:
                if not _executor_is_filed(paths, cid):
                    raise EngineError(
                        "seed_executor_unfiled:%s" % cid,
                        "seed executor %s has no character file" % cid,
                    )
            for cid in ids:
                if cid not in participants:
                    raise EngineError(
                        "seed_executor_not_participant:%s" % cid,
                        "seed executor %s is not a participant" % cid,
                    )
    # v1.88: a diced ignition actor must be on stage even when seed
    # select was skipped — candidates are pre-seated in the shell
    # candidates are pre-seated; the dice only names which one.
    for row in ignition_mod.fired_records(current):
        for actor in ignition_mod.record_actors(row):
            if not _executor_is_filed(paths, actor):
                raise EngineError(
                    "seed_executor_unfiled:%s" % actor,
                    "ignition actor %s has no character file" % actor,
                )
            if actor not in participants:
                raise EngineError(
                    "seed_executor_not_participant:%s" % actor,
                    "ignition actor %s is not a participant; pre-seat the "
                    "entry rows in the segment shell" % actor,
                )
    _enforce_seed_intimacy_gate(current, paths)


def _archive_segment_id(path, arch):
    if isinstance(arch, dict):
        seg_id = arch.get("segment_id")
        if isinstance(seg_id, str) and seg_id.strip():
            return seg_id.strip()
    name = path.stem
    prefix = "segment_"
    if name.startswith(prefix) and len(name) > len(prefix):
        return name[len(prefix):]
    return name


def _direction_inputs_checksum(body):
    """SHA-256 of the pack body in canonical JSON, excluding `checksum`."""
    payload = {key: value for key, value in body.items() if key != "checksum"}
    return sha256_text(canonical_json(payload))


def _direction_inputs_fingerprint(
    current, world, params_section, compartment_checksum, behaviors_checksum
):
    """Binding fingerprint: screening, participants, world, params, cockpit, ledger.

    `params_checksum` is the canonical JSON of the params section.
    `compartment_checksum` is the protagonist cockpit, or null when that
    character has no persistent record. `behaviors_checksum` is the
    active behavior rows, or null when the ledger file is absent.
    A later change to screening, participants, world, params, or the
    cockpit makes set-direction stale until the pack is assembled again.
    """
    screening = current.get("seed_screening") if isinstance(current, dict) else None
    participants = current.get("participants") if isinstance(current, dict) else None
    version = world.get("version") if isinstance(world, dict) else None
    return {
        "seed_screening": copy.deepcopy(screening) if screening is not None else {},
        "participants": copy.deepcopy(participants) if isinstance(participants, list) else [],
        "world_version": version,
        "params_checksum": sha256_text(canonical_json(params_section)),
        "compartment_checksum": compartment_checksum,
        "behaviors_checksum": behaviors_checksum,
    }


def _load_direction_inputs_pack(paths, seg_id):
    pack_path = paths.direction_inputs(seg_id)
    if not pack_path.is_file():
        raise EngineError(
            "direction_inputs_missing",
            "work/%s/direction_inputs.json is missing" % seg_id,
        )
    pack = read_json(pack_path)
    require_object(pack, "direction_inputs", code="direction_inputs_missing")
    return pack


def _enforce_direction_inputs_gate(current, paths, based_on_inputs=None):
    """Bind set-direction (and close) to the assembled input pack.

    Order: missing pack, stale fingerprint, then checksum mismatch.
    Returns the verified checksum.
    """
    seg_id = current.get("segment_id")
    pack = _load_direction_inputs_pack(paths, seg_id)
    world = read_json(paths.world)
    compartment = _direction_compartment_section(paths, current)
    stored_fp = pack.get("fingerprint") if isinstance(pack.get("fingerprint"), dict) else {}
    bound = isinstance(current, dict) and "based_on_inputs" in current
    if bound and isinstance(pack.get("params"), dict):
        # The direction is already bound. Params may legitimately move
        # after binding (a stock correction migration, an in-segment
        # settlement write); none of that changes the pack the operator
        # judged. Use the pack's stored params section, not live params.
        # Same exemption as compartment/behaviors below.
        fresh_params = pack["params"]
    else:
        fresh_params = _direction_params_section(paths, current.get("participants"))
    if bound and "compartment_checksum" in stored_fp:
        # The direction is already bound. Her cockpit record is
        # legitimately appended to after binding (a frontend exchange
        # touch, a seam adoption rebinding its refs), and none of that
        # changes the pack the operator judged. Recomputing the live
        # record here would make close stale, and there is no command
        # that rewrites based_on_inputs. Same exemption as the
        # behavior ledger below.
        csum = stored_fp.get("compartment_checksum")
        include_compartment = True
    elif bound:
        csum = None
        include_compartment = False
    else:
        csum = compartment["checksum"]
        include_compartment = True
    if bound and "behaviors_checksum" in stored_fp:
        # The direction is already bound. An in-segment behavior add is a
        # new determination, not a change to the pack the operator judged.
        # Recomputing the live ledger here would make close stale, and
        # there is no command that rewrites based_on_inputs.
        bsum = stored_fp.get("behaviors_checksum")
        include_behaviors = True
    elif bound:
        bsum = None
        include_behaviors = False
    else:
        bsum, _rows = constraint_checksum(paths, current)
        include_behaviors = True
    current_fp = _direction_inputs_fingerprint(
        current, world, fresh_params, csum, bsum
    )
    if not include_compartment:
        current_fp.pop("compartment_checksum", None)
    if not include_behaviors:
        current_fp.pop("behaviors_checksum", None)
    if canonical_json(current_fp) != canonical_json(stored_fp):
        raise EngineError(
            "direction_inputs_stale",
            "direction inputs fingerprint does not match current screening, "
            "participants, world version, parameter state, compartment, "
            "or behavior ledger",
        )
    expected = _direction_inputs_checksum(pack)
    stored = pack.get("checksum")
    if based_on_inputs != expected or stored != expected:
        raise EngineError(
            "direction_inputs_mismatch",
            "based_on_inputs does not match the current direction inputs checksum",
        )
    return expected


def _direction_inputs_for_close(current, paths):
    """Re-check the C12A binding and return the pack to archive.

    A segment with no `based_on_inputs` field is pre-C12A and is not
    gated. The field's presence is the mark, matching Addendum 11's
    field-existence exemption.
    """
    if not isinstance(current, dict) or "based_on_inputs" not in current:
        return None
    _enforce_direction_inputs_gate(
        current, paths, based_on_inputs=current.get("based_on_inputs")
    )
    return _load_direction_inputs_pack(paths, current["segment_id"])


def _fired_seed_records(current, seeds):
    """One row per fired pool: seeds.json entry verbatim + C11 ids.

    Reads both fired-record shapes via _fired_seed_candidates, so the
    direction pack carries the fired entry even when seed select was
    skipped (v1.88+ ignition record only). `executor_ids` is copied
    only when that key is already on the record. The engine does not
    invent an executor field.
    """
    pool_index = {}
    for pool in seeds.get("pools") or []:
        if isinstance(pool, dict) and pool.get("pool_id") is not None:
            pool_index[str(pool.get("pool_id"))] = pool
    rows = []
    for pool_id, seed_id, rec in _fired_seed_candidates(current):
        entry = None
        pool = pool_index.get(pool_id) or {}
        for item in pool.get("entries") or []:
            if isinstance(item, dict) and str(item.get("id")) == seed_id:
                entry = copy.deepcopy(item)
                break
        row = {
            "pool_id": pool_id,
            "selected": seed_id,
            "entry": entry,
        }
        if rec.get("actor") is not None:
            row["actor"] = rec.get("actor")
        if rec.get("actors"):
            row["actors"] = copy.deepcopy(rec.get("actors"))
        if "executor_ids" in rec:
            row["executor_ids"] = copy.deepcopy(rec.get("executor_ids"))
        rows.append(row)
    return rows


def _four_part_world_state(world, character_id):
    chars = world.get("characters") if isinstance(world, dict) else None
    if not isinstance(chars, dict) or character_id not in chars:
        return None
    rec = chars.get(character_id)
    if not isinstance(rec, dict):
        return None
    return {part: rec.get(part) for part in STATE_PARTS}


def _constraint_field_of(current, paths):
    for field, _owner in _iter_constraint_field_owners(current, paths):
        if isinstance(field, dict):
            return field
    return None


def _present_persons(current, paths, world):
    """Participants plus constraint-field arrivers/witnesses as stored."""
    people = []
    raw = current.get("participants") if isinstance(current, dict) else None
    if not isinstance(raw, list):
        raw = []
    absent = set(presence_mod.absent_candidates(current) or [])
    for pid in raw:
        cid = str(pid)
        people.append(
            {
                "id": cid,
                "character_file_exists": _executor_is_filed(paths, cid),
                "world_state": _four_part_world_state(world, cid),
                "absent": cid in absent,
            }
        )
    possible_arrivers = []
    witnesses = []
    field = _constraint_field_of(current, paths)
    if isinstance(field, dict):
        spaces = field.get("spaces")
        if isinstance(spaces, list):
            for space in spaces:
                if not isinstance(space, dict) or "possible_arrivers" not in space:
                    continue
                possible_arrivers.append(
                    {
                        "space_id": space.get("space_id"),
                        "possible_arrivers": copy.deepcopy(space.get("possible_arrivers")),
                    }
                )
        if "witness_derivations" in field:
            witnesses = copy.deepcopy(field.get("witness_derivations"))
    return {
        "participants": people,
        "possible_arrivers": possible_arrivers,
        "witnesses": witnesses,
    }


def _protagonist_id(current):
    """First participant. The live dataset puts the protagonist first."""
    participants = current.get("participants") if isinstance(current, dict) else None
    if isinstance(participants, list) and participants:
        return str(participants[0])
    return None


def _direction_compartment_section(paths, current):
    """Protagonist cockpit snapshot for the direction pack.

    `checksum` is null when the protagonist has no persistent
    record and is the cockpit_checksum of the full record. The
    record body is an excerpt of the file `compartment touch`
    writes, with narrative_digest omitted (record_excerpt /
    omitted_fields).
    """
    character_id = _protagonist_id(current)
    record = None
    checksum = None
    if character_id:
        record = read_cockpit(paths, character_id)
        if record is not None:
            # Checksum binds the FULL record (fingerprint semantics
            # unchanged); the pack body carries an excerpt without
            # narrative_digest (direction_inputs extract).
            checksum = cockpit_checksum(record)
            record = {
                key: copy.deepcopy(value)
                for key, value in record.items()
                if key != "narrative_digest"
            }
    return {
        "character_id": character_id,
        "present": record is not None,
        "checksum": checksum,
        "record": record,
        "record_excerpt": True,
        "omitted_fields": ["narrative_digest"],
    }


def _protagonist_state(current, paths, world):
    """State of the first participant (the protagonist is listed first).

    The engine does not hard-code a character id. psych_state is copied
    from the character file verbatim. relation_keys is the relations
    map's key list in stored order.
    """
    cid = _protagonist_id(current)
    file_exists = bool(cid) and _executor_is_filed(paths, cid)
    psych_state = None
    relation_keys = []
    if file_exists:
        character = read_json(paths.character(cid))
        if "psych_state" in character:
            psych_state = character.get("psych_state")
        relations = character.get("relations")
        if isinstance(relations, dict):
            relation_keys = list(relations.keys())
    return {
        "character_id": cid,
        "world_state": _four_part_world_state(world, cid) if cid else None,
        "psych_state": psych_state,
        "relation_keys": relation_keys,
        "character_file_exists": file_exists,
    }


def _precedent_index(paths):
    """Slim index rows over archive/segment_*.json, in filename order.

    Each row carries only what the direction stage may consume from
    a prior segment (v1.81): its identity, date, scene, participants,
    the ceiling_tier it certified and the tier it adopted. The
    direction prose — limit analysis, the three tier texts, the
    per-grade rationales, state analysis — never enters the index;
    the full direction record stays in the segment's own archive,
    retrievable by segment_id for deep lookup. This completes the
    2026-12-10 ruling (precedent carries the tier, never the route)
    inside the index itself: the earlier form stripped only
    ceiling_route and still shipped the rest of the prose, roughly
    2.7K chars per segment, growing without bound and re-read on
    every segment generation. Legacy archives whose direction
    predates the ceiling_tier field index with ceiling_tier null —
    the index reports what the record carries, nothing inferred."""
    rows = []
    if not paths.archive.is_dir():
        return rows
    for path in sorted(paths.archive.glob("segment_*.json")):
        if not path.is_file():
            continue
        try:
            arch = read_json(path)
        except EngineError:
            continue
        if not isinstance(arch, dict):
            continue
        direction = arch.get("direction")
        if not isinstance(direction, dict):
            direction = {}
        start = arch.get("start")
        rows.append(
            {
                "segment_id": _archive_segment_id(path, arch),
                "date": start[:10]
                if isinstance(start, str) and len(start) >= 10
                else None,
                "scene": arch.get("activity"),
                "participants": copy.deepcopy(arch.get("participants")),
                "ceiling_tier": direction.get("ceiling_tier"),
                "adopted": direction.get("adopted"),
            }
        )
    return rows


def _slice_precedent_index(rows, current, limit=40):
    """Slice the full precedent index for one segment's direction pack.

    Keeps rows whose participants intersect the segment's
    non-protagonist participants (protagonist is participants[0]) or
    whose scene equals the segment activity, most recent `limit` by
    date (ties / missing dates fall back to index order), returned in
    chronological order. Also returns the summary over the FULL row
    set. `_precedent_index` itself still produces every row.
    """
    participants = current.get("participants") if isinstance(current, dict) else None
    others = set()
    if isinstance(participants, list) and len(participants) > 1:
        others = {str(pid) for pid in participants[1:]}
    activity = current.get("activity") if isinstance(current, dict) else None
    matched = []
    for idx, row in enumerate(rows):
        row_participants = row.get("participants")
        row_ids = (
            {str(pid) for pid in row_participants}
            if isinstance(row_participants, list)
            else set()
        )
        if (others and row_ids & others) or (
            activity is not None and row.get("scene") == activity
        ):
            matched.append((idx, row))
    matched.sort(
        key=lambda pair: (pair[1].get("date") or "", pair[0]), reverse=True
    )
    sliced = [row for _idx, row in reversed(matched[:limit])]
    by_adopted = {"open": 0, "normal": 0, "conservative": 0}
    for row in rows:
        adopted = row.get("adopted")
        if adopted in by_adopted:
            by_adopted[adopted] += 1
    summary = {
        "total_rows": len(rows),
        "sliced_rows": len(sliced),
        "by_adopted": by_adopted,
    }
    return sliced, summary


def _enforce_mechanism_families_gate(direction, seg_class):
    """Direction must declare its candidate mechanism families.

    Armed only at set-direction certification and only for
    multi_escalated segments (2026-12-10): the direction names at least
    two distinct candidate mechanism families, so the beat stage has
    a real mechanism competition to run (Q34(1)). Extent competition
    inside one family is the ladder's business (Q38(4)), not a
    substitute for a second family. Stored directions are never
    re-checked — no retroactive findings on older directions."""
    if seg_class != "multi_escalated":
        return
    families = direction.get("mechanism_families") if isinstance(direction, dict) else None
    distinct = []
    if isinstance(families, list):
        for family in families:
            if isinstance(family, str) and family.strip() and family.strip() not in distinct:
                distinct.append(family.strip())
    if len(distinct) < 2:
        raise EngineError(
            "mechanism_families_missing",
            "multi_escalated direction must declare at least two distinct "
            "mechanism_families (the candidate mechanism families the "
            "beat stage competes over); got %r" % (families,),
        )


def _normalize_next_step_targets(payload):
    """Canonical home of next_step_targets is direction.next_step_targets.

    The direction template skeleton, master, and the close-time plan
    reconciliation all place/read it inside `direction`; the gate
    historically read the top-level payload key, so a template-shaped
    submission was falsely refused direction_next_step_missing while
    a top-level submission passed the gate but was never stored where
    close reads it. Legacy compat (explicit): a top-level
    `next_step_targets` is folded into `direction` before the gate
    and storage, so the stored record is always canonical. Both
    present and unequal is ambiguous and refused.
    """
    if not isinstance(payload, dict) or "next_step_targets" not in payload:
        return
    direction = payload.get("direction")
    if not isinstance(direction, dict):
        return
    top = payload.pop("next_step_targets")
    if "next_step_targets" not in direction:
        direction["next_step_targets"] = top
    elif direction["next_step_targets"] != top:
        raise EngineError(
            "direction_next_step_conflict",
            "next_step_targets filed both at top level and inside "
            "direction with different content; the canonical home is "
            "direction.next_step_targets (template skeleton) — file "
            "it there only",
        )


def _enforce_next_step_targets_gate(paths, current, direction):
    """Direction must target every pushed structured next_step (v1.84).

    For each participant whose latest outlook record is structured
    (it carries a next_step cell — the same record the outlook_latest
    seat pushes), the direction must carry a next_step_targets entry
    {actor, outlook_ref, plan}: how this segment's grain targets aim
    at that next step, or which beat-start fact blocks it. Armed only
    at set-direction; stored directions are never re-checked.
    """
    targets = []
    if isinstance(direction, dict) and isinstance(
        direction.get("next_step_targets"), list
    ):
        targets = [
            row for row in direction["next_step_targets"] if isinstance(row, dict)
        ]
    # v1.98: absent candidates are not targeted — their next_step
    # simply does not come due in a segment they are not in, and
    # no close review is owed for them.
    absent = set(presence_mod.absent_candidates(current) or [])
    for row in targets:
        presence_mod.enforce_not_absent(
            current, row.get("actor"), "direction.next_step_targets")
    for pid in current.get("participants") or []:
        pid = str(pid)
        if pid in absent:
            continue
        entry = record_latest_entry(paths, pid, "outlook")
        if entry is None or entry.get("status") == "superseded":
            continue
        full = record_get(paths, entry["id"])
        if full is None or not isinstance(full.get("next_step"), dict):
            continue
        match = None
        for row in targets:
            if str(row.get("actor")) == pid and str(row.get("outlook_ref")) == str(
                entry["id"]
            ):
                match = row
                break
        if match is None:
            raise EngineError(
                "direction_next_step_missing",
                "participant %s has a structured outlook (%s) whose "
                "next_step the direction does not target: direction."
                "next_step_targets must carry {actor, outlook_ref, plan} "
                "for the actor" % (pid, entry["id"]),
            )
        target = match.get("target")
        if target is not None:
            _ctx = _abc_ctx(paths, current)
            if _ctx is None:
                raise EngineError(
                    "abc_coordinate_invalid",
                    "next_step_targets target filed but no abc.json",
                )
            abc_mod.validate_coordinate(
                _ctx["table"], target, "next_step_targets.target"
            )
        plan = match.get("plan")
        if not isinstance(plan, str) or not plan.strip():
            raise EngineError(
                "direction_next_step_missing",
                "next_step_targets entry for %s carries no plan" % pid,
            )


def _enforce_c12b_gate(current, paths, direction):
    """State analysis, per-grade rationales, and one adversarial review."""
    participants = current.get("participants") if isinstance(current, dict) else None
    validate_c12b_direction(
        direction,
        participants,
        _steps_by_segment(paths, current),
        _all_characters(paths),
    )


def _c12b_findings(archives, paths):
    """Recheck archived directions that carry any C12B field.

    The mark is any of state_analysis, state_analysis_note,
    grade_rationales, forward_selection, or adversarial_review on
    `direction`. An archive with none of those keys is pre-C12B and
    is not scanned. The open segment is not scanned. Finding codes
    are the gate codes with the segment id deep_landed after the base.
    """
    findings = []
    characters = _all_characters(paths)
    steps = _steps_by_segment(paths, None)
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        direction = arch.get("direction")
        if not direction_has_c12b_fields(direction):
            continue
        try:
            validate_c12b_direction(
                direction,
                arch.get("participants"),
                steps,
                characters,
            )
        except EngineError as exc:
            seg_id = _archive_segment_id(path, arch)
            findings.append(
                {
                    "kind": c12b_finding_kind(exc.code, seg_id),
                    "segment_id": seg_id,
                    "detail": exc.detail,
                }
            )
    return findings


def _direction_proof_findings(archives):
    """Recheck archived directions that carry a ceiling certificate.

    The mark is ceiling_tier or ceiling_route on `direction`. An
    archive with neither key predates the gate and is not scanned; a
    legacy tier_rejections key alone is not a mark and is ignored.
    Finding kinds are the gate codes with the segment id appended.
    The open segment is not scanned.
    """
    findings = []
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        direction = arch.get("direction")
        if not direction_has_proof_fields(direction):
            continue
        try:
            validate_direction_proof(direction, required=False)
        except EngineError as exc:
            seg_id = _archive_segment_id(path, arch)
            findings.append(
                {
                    "kind": "%s:%s" % (exc.code, seg_id),
                    "segment_id": seg_id,
                    "detail": exc.detail,
                }
            )
    return findings




def _segment_narrative_texts(seg):
    """Yield (where, text) narrative strings carried by a segment record.

    The reconciliation surface for the schedule check: the step texts
    (steps' action/outcome) and the close writeback narrative (the
    per-participant closing summaries in participant_states, including
    derivation strings).
    """
    for idx, step in enumerate(seg.get("steps") or []):
        if not isinstance(step, dict):
            continue
        for key in ("action", "outcome"):
            value = step.get(key)
            if isinstance(value, str) and value:
                yield "step %d %s" % (idx + 1, key), value
    states = seg.get("participant_states")
    if isinstance(states, dict):
        for cid in sorted(states):
            state = states[cid]
            if not isinstance(state, dict):
                continue
            for key in sorted(state):
                value = state[key]
                if isinstance(value, str) and value:
                    yield "writeback %s %s" % (cid, key), value
                elif isinstance(value, dict):
                    for sub in sorted(value):
                        sub_value = value[sub]
                        if isinstance(sub_value, str) and sub_value:
                            yield (
                                "writeback %s %s.%s" % (cid, key, sub),
                                sub_value,
                            )


def _schedule_fact_findings(archives, current, paths):
    """Flag narrative that contradicts a segment's declared schedule.

    The mark is a structured `schedule_fact` object on the segment's
    `basis` (weekday / has_class / class_time, filed at shell time
    since 2026-12-10). A segment without the field — every stock
    segment predating it — is skipped outright, so the check never
    manufactures findings on history. Only the fixed direct-statement
    phrase sets are reconciled: on a class day, "no class today"
    in the step texts or the close writeback contradicts the fact; on
    a class-free day, "class today"
    does. The open segment and the archives are both scanned.
    """
    findings = []
    records = []
    if isinstance(current, dict):
        records.append((paths.segment_current, current))
    records.extend(archives)
    for path, seg in records:
        if not isinstance(seg, dict):
            continue
        basis = seg.get("basis")
        if not isinstance(basis, dict):
            continue
        fact = basis.get("schedule_fact")
        if not isinstance(fact, dict):
            continue
        has_class = fact.get("has_class")
        if not isinstance(has_class, bool):
            continue
        _phrases_cfg = config_mod.load_config(paths.root).get("schedule_phrases") or {}
        phrases = tuple(_phrases_cfg.get("lacks") or ()) if has_class else tuple(_phrases_cfg.get("has") or ())
        seg_id = _archive_segment_id(path, seg)
        seen = set()
        for where, text in _segment_narrative_texts(seg):
            for phrase in phrases:
                if phrase in seen or phrase not in text:
                    continue
                seen.add(phrase)
                findings.append(
                    {
                        "kind": "schedule_narrative_conflict:%s" % seg_id,
                        "segment_id": seg_id,
                        "detail": (
                            "segment %s schedule_fact has_class=%s but %s "
                            "states 「%s」" % (seg_id, has_class, where, phrase)
                        ),
                    }
                )
    return findings


def _direction_inputs_findings(archives):
    """Flag C12A archives that have direction but no archived input pack.

    The C12A mark is the `based_on_inputs` field on the archive. A
    historical record with no such field is exempt, including one that
    has a direction object and no `basis.direction_inputs`.
    """
    findings = []
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        if "based_on_inputs" not in arch:
            continue
        direction = arch.get("direction")
        has_direction = isinstance(direction, dict) and len(direction) > 0
        if not has_direction:
            continue
        basis = arch.get("basis") if isinstance(arch.get("basis"), dict) else {}
        if "direction_inputs" in basis and basis.get("direction_inputs") is not None:
            continue
        seg_id = _archive_segment_id(path, arch)
        findings.append(
            {
                "kind": "direction_inputs_missing:%s" % seg_id,
                "segment_id": seg_id,
                "detail": (
                    "archived segment %s has direction but no basis.direction_inputs"
                    % seg_id
                ),
            }
        )
    return findings


def _cockpit_owner_ids(paths):
    folder = paths.protagonist_compartments
    if not folder.is_dir():
        return set()
    return {item.stem for item in folder.glob("*.json") if item.is_file()}


def _enforce_derivation_writeback(paths, current, closing_parts):
    """A fact-named participant without a cockpit needs a derivation.

    See the module patch note: conclusion, basis, account, outlook.
    The same participant must also file a state_psych cell — the actor's
    current psychological state at close, the only source of the
    psych_state writeback (the psych cell is the segment-end
    summary and is archived only). A missing or empty state_psych
    is rejected on the same code: the state cell is part of what
    the derivation gate exists to guarantee, a derived forward
    state rather than a narrated summary. Error code:
    derivation_missing. Scoped to segments the cockpit owner takes
    part in; no cockpit in the dataset, no requirement.
    """
    owners = _cockpit_owner_ids(paths)
    if not owners or not owners.intersection(current.get("participants") or []):
        return []
    warnings = []
    facts, _claims = _load_open_fact_doc(paths, current, _all_characters(paths))
    acting = []
    for fact in facts:
        for cid in fact_acting_ids(fact):
            if cid not in acting:
                acting.append(cid)
    for cid in acting:
        presence_mod.enforce_not_absent(current, cid, "segment facts")
    for cid in acting:
        if cid in owners:
            continue
        entry = closing_parts.get(cid)
        derivation = entry.get("derivation") if isinstance(entry, dict) else None
        if not isinstance(derivation, dict):
            raise EngineError(
                "derivation_missing",
                "closing state for %s carries no derivation: a "
                "participant's post-event state must be derived in "
                "their own seat, not narrated by the settler" % cid,
            )
        # Director-layer leak fix (2026-12-16): a derivation is the
        # actor's own conclusion/basis/account/outlook only. The
        # all-actor next_step_targets reconciliation lives in the
        # segment-level closing.next_step_review, never inside one
        # actor's derivation (D24-T3 filed the full roster review
        # in both actors' conclusions).
        _extra = set(derivation) - {"conclusion", "basis", "account", "outlook"}
        if _extra:
            raise EngineError(
                "derivation_director_leak",
                "derivation for %s carries extra field(s) %s: only "
                "conclusion/basis/account/outlook belong here; the "
                "segment review goes in closing.next_step_review"
                % (cid, ", ".join(sorted(_extra))),
            )
        _others = [
            str(p) for p in current.get("participants") or []
            if str(p) != cid and str(p) not in owners
        ]
        def _strings(obj):
            if isinstance(obj, str):
                yield obj
            elif isinstance(obj, dict):
                for v in obj.values():
                    yield from _strings(v)
            elif isinstance(obj, list):
                for v in obj:
                    yield from _strings(v)
        for _text in _strings(derivation):
            if "next_step_targets" in _text or any(
                other in _text for other in _others
            ):
                raise EngineError(
                    "derivation_director_leak",
                    "derivation for %s reviews other actors' "
                    "next_step_targets: file that reconciliation in "
                    "closing.next_step_review, not in the actor's derivation"
                    % cid,
                )
        for field in ("conclusion", "account"):
            nonempty_text(
                derivation.get(field),
                "derivation.%s for %s" % (field, cid),
                code="derivation_missing",
            )
        # v1.84: the outlook is a structured object, not prose —
        # {lessons, next_step: {kind, text}, gist}. A string outlook
        # (the pre-v1.84 shape) is rejected on the same code: the
        # split cells are what the outlook_latest seat pushes and
        # what the next segment's pushed_response gate binds to.
        validate_outlook_object(
            derivation.get("outlook"),
            "derivation.outlook for %s" % cid,
            code="derivation_missing",
        )
        # v1.87: a coordinate next_step target must exist in the
        # table and sit above the actor's achieved coordinate in
        # that A (C+1 / new form same cell / B+1 all read as >).
        _target = (
            (derivation.get("outlook") or {}).get("next_step") or {}
        ).get("target")
        if _target is not None:
            _ctx = _abc_ctx(paths, current)
            if _ctx is None:
                raise EngineError(
                    "abc_coordinate_invalid",
                    "outlook target filed but the dataset has no abc.json",
                )
            _coord = abc_mod.validate_coordinate(
                _ctx["table"], _target, "outlook.next_step.target"
            )
            _achieved = (
                (_ctx["coordinates"].get(cid) or {}).get(_coord["a"]) or {}
            )
            if _achieved and (_coord["b"], _coord["c"]) <= (
                _achieved["b"],
                _achieved["c"],
            ):
                raise EngineError(
                    "abc_coordinate_invalid",
                    "outlook target %s does not exceed %s achieved %s "
                    "in %s" % (_coord, cid, _achieved, _coord["a"]),
                )
            # Pool-row reachability warning: a target above this
            # segment pool's row interval is not reachable in that
            # pool; warn, do not reject.
            _seeds = read_json_optional(paths.seeds) or {}
            _pools = (
                (current.get("basis") or {}).get("seed_pools") or []
            )
            for _pool in _seeds.get("pools") or []:
                if _pool.get("pool_id") not in _pools:
                    continue
                for _entry in _pool.get("entries") or []:
                    for _row in ignition_mod.entry_rows(_entry):
                        if str(_row.get("actor")) != cid:
                            continue
                        _rng = ignition_mod.row_b_range(_row)
                        if _rng is not None and _coord["b"] > _rng[1]:
                            _lo, _hi = _rng
                            warnings.append(
                                "outlook target %sB%s for %s exceeds "
                                "the actor's %s pool row interval B%s-B%s; "
                                "unreachable in that pool"
                                % (_coord["a"], _coord["b"], cid,
                                   _pool.get("pool_id"), _lo, _hi)
                            )
        basis = derivation.get("basis")
        if (
            not isinstance(basis, list)
            or not basis
            or any(
                not isinstance(item, str) or not item.strip() for item in basis
            )
        ):
            raise EngineError(
                "derivation_missing",
                "derivation.basis for %s must cite the character's own "
                "personality or parameters" % cid,
            )
        nonempty_text(
            entry.get("state_psych"),
            "state_psych for %s" % cid,
            code="derivation_missing",
        )
    return warnings


def _fact_named_actor_ids(paths, current):
    """Non-cockpit-owner participants the segment's facts cast.

    The same fact source and scoping as the derivation gate: only in
    segments a cockpit owner takes part in; a pre-listed seat the
    facts never cast is not an actor.
    """
    owners = _cockpit_owner_ids(paths)
    if not owners or not owners.intersection(current.get("participants") or []):
        return []
    facts, _claims = _load_open_fact_doc(paths, current, _all_characters(paths))
    acting = []
    for fact in facts:
        for cid in fact_acting_ids(fact):
            if cid not in acting and cid not in owners:
                acting.append(cid)
    return acting


def _enforce_experience_gist(paths, current, closing_parts):
    """Fact-named participants must file an experience gist (v1.84).

    The closing entry of every non-protagonist participant the facts
    cast carries `experience_gist` (<= 80 chars: what happened, the
    mechanism, the outcome — at gist granularity). The engine files
    the actor's experience records with that gist, and the counterpart_recent
    seat pushes gist + keys only, so the gist is the only form in
    which the actor's experience may enter a later package. Missing or
    overlong: experience_gist_missing.
    """
    for cid in _fact_named_actor_ids(paths, current):
        entry = closing_parts.get(cid)
        gist = entry.get("experience_gist") if isinstance(entry, dict) else None
        if not isinstance(gist, str) or not gist.strip():
            raise EngineError(
                "experience_gist_missing",
                "closing state for %s carries no experience_gist: a "
                "fact-named participant's experience lands in the actor's "
                "record store with a gist (<= 80 chars), which is the "
                "only granularity a later package may push" % cid,
            )
        if len(gist) > 80:
            raise EngineError(
                "experience_gist_missing",
                "experience_gist for %s is %s chars; the limit is 80"
                % (cid, len(gist)),
            )


def _apply_character_writebacks(paths, current, closing_parts, characters):
    """Write a fact-named participant's forward state back.

    Engine writeback at close (2026-12-10), at the same position as
    the progression booking; executors never hand-edit character
    files. For every non-protagonist participant the segment's facts
    cast — the same fact source as the derivation gate — who carries
    a derivation in the closing:

    - the derivation's outlook becomes an outlook record in the actor's
      record store (v1.80; before, a memory entry in the actor's character
      file), so the review of what he did and what he plans next is
      pushed into the actor's next derivation package through the
      outlook_latest seat;
    - the closing entry's state_psych cell — the actor's current
      psychological state at close — replaces the character's
      psych_state, which otherwise still holds its initialization
      text. The psych cell is the segment-end psychological
      summary: it is archived with the segment and is never a
      writeback source (the two cells were split on 2026-12-10
      after the summary cell's recaps were piped into psych_state
      under the matching name).

    A participant the facts never cast — a seat pre-listed on the
    roster who never entered — receives neither entry nor psych
    writeback: a seat is not an experience. Scoped like the
    derivation gate: only in segments the cockpit owner takes part
    in. The derivation gate has already rejected a cast participant
    whose outlook is missing or empty (derivation_missing), so the
    guards below are defensive. Returns (written ids, outlook
    records to append).
    """
    owners = _cockpit_owner_ids(paths)
    if not owners or not owners.intersection(current.get("participants") or []):
        return [], []
    facts, _claims = _load_open_fact_doc(paths, current, _all_characters(paths))
    acting = []
    for fact in facts:
        for cid in fact_acting_ids(fact):
            if cid not in acting:
                acting.append(cid)
    seg_id = str(current["segment_id"])
    stamp = str(current.get("end") or "")
    written = []
    outlook_records = []
    for cid in acting:
        if cid in owners or cid not in characters:
            continue
        entry = closing_parts.get(cid)
        derivation = entry.get("derivation") if isinstance(entry, dict) else None
        if not isinstance(derivation, dict):
            continue
        outlook = derivation.get("outlook")
        if not isinstance(outlook, dict):
            continue
        character = characters[cid]
        # v1.84: the outlook lands as a structured record — lessons
        # and next_step stored as fields, gist as the seat-facing
        # summary; the record's text is the gist, never a prose plan.
        outlook_records.append(
            {
                "character": cid,
                "type": "outlook",
                "counterpart": (_protagonist_id(current) or config_mod.protagonist_id(paths.root)) if (_protagonist_id(current) or config_mod.protagonist_id(paths.root)) in (current.get("participants") or []) else None,
                "date": stamp,
                "segment_id": seg_id,
                "status": "active",
                "text": outlook.get("gist") or "",
                "gist": outlook.get("gist") or "",
                "lessons": outlook.get("lessons"),
                "next_step": copy.deepcopy(outlook.get("next_step")),
            }
        )
        state_psych = entry.get("state_psych")
        if isinstance(state_psych, str) and state_psych.strip():
            character["psych_state"] = state_psych
        written.append(cid)
    return written, outlook_records


def _fact_participant_findings(archives):
    """Flag settled segments whose facts cast a non-participant.

    Read-only mirror of the submission-time fact_nonparticipant
    check, for archives written before it existed or repaired
    by hand. Acting parties are a fact's subject, pair endpoints
    and fact-level participants; witnesses are not acting
    parties.
    """
    findings = []
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        facts = arch.get("facts")
        if not isinstance(facts, list):
            continue
        participants = _segment_participant_ids(arch)
        offenders = []
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            for cid in fact_acting_ids(fact):
                if cid not in participants and cid not in offenders:
                    offenders.append(cid)
        if offenders:
            seg_id = _archive_segment_id(path, arch)
            findings.append(
                {
                    "kind": "fact_nonparticipant",
                    "segment": seg_id,
                    "characters": offenders,
                    "detail": "segment %s facts name %s outside its "
                    "participants" % (seg_id, ", ".join(offenders)),
                }
            )
    return findings


def _derivation_writeback_findings(archives, paths):
    """Flag settled segments whose archived states carry no derivation.

    Read-only mirror of _enforce_derivation_writeback, for archives
    written before the close check existed. Archives without a
    facts list cannot be judged and are skipped.
    """
    owners = _cockpit_owner_ids(paths)
    if not owners:
        return []
    findings = []
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        facts = arch.get("facts")
        if not isinstance(facts, list):
            continue
        participants = _segment_participant_ids(arch)
        if not owners.intersection(participants):
            continue
        states = arch.get("participant_states")
        if not isinstance(states, dict):
            states = {}
        offenders = []
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            for cid in fact_acting_ids(fact):
                if cid in owners or cid in offenders:
                    continue
                entry = states.get(cid)
                if not (
                    isinstance(entry, dict)
                    and isinstance(entry.get("derivation"), dict)
                ):
                    offenders.append(cid)
        if offenders:
            seg_id = _archive_segment_id(path, arch)
            findings.append(
                {
                    "kind": "derivation_missing",
                    "segment": seg_id,
                    "characters": offenders,
                    "detail": "segment %s states for %s carry no derivation"
                    % (seg_id, ", ".join(offenders)),
                }
            )
    return findings


def _seed_executor_findings(archives):
    """Flag archived executor ids that are not participants of that segment.

    A pool row with no `executor_ids` key is a pre-C11 record and is
    skipped, even when it fired and selected a seed. The key being
    present is what opts the row in. An empty or unusable value has no
    id to compare, so it is not this finding.
    """
    findings = []
    seen = set()
    for path, arch in archives:
        if not isinstance(arch, dict):
            continue
        seg_id = _archive_segment_id(path, arch)
        participants = _segment_participant_ids(arch)
        for pools in _segment_pool_lists(arch):
            for rec in pools:
                if not isinstance(rec, dict) or "executor_ids" not in rec:
                    continue
                value = rec.get("executor_ids")
                if not isinstance(value, list):
                    continue
                for item in value:
                    if not isinstance(item, str) or not item.strip():
                        continue
                    cid = item.strip()
                    if cid in participants:
                        continue
                    kind = "seed_executor_not_participant:%s:%s" % (seg_id, cid)
                    if kind in seen:
                        continue
                    seen.add(kind)
                    findings.append(
                        {
                            "kind": kind,
                            "segment_id": seg_id,
                            "character_id": cid,
                            "detail": (
                                "seed executor %s is not a participant of %s"
                                % (cid, seg_id)
                            ),
                        }
                    )
    return findings


def _screening_done(screening):
    if not screening:
        return False
    if isinstance(screening, dict) and screening.get("completed"):
        return True
    if isinstance(screening, dict) and screening.get("pools"):
        return True
    if isinstance(screening, list) and len(screening) > 0:
        return True
    return False


def _require_participant(current, character_id):
    participants = [str(p) for p in current.get("participants") or []]
    if str(character_id) not in participants:
        raise EngineError("not_participant", "%s is not a participant" % character_id)


def _grain_no(grain_no):
    try:
        n = int(grain_no)
    except (TypeError, ValueError):
        raise EngineError("invalid_grain", "grain_no must be an integer")
    if n < 1 or n > 5:
        raise EngineError("invalid_grain", "grain_no must be 1..5")
    return n


def _assert_compartment_schema(compartment, character_id):
    require_object(compartment, "compartment %s" % character_id, code="missing_compartment")
    extra = [k for k in compartment.keys() if k not in COMPARTMENT_KEYS]
    if extra:
        raise EngineError(
            "invalid_compartment",
            "compartment %s extra keys: %s" % (character_id, ", ".join(extra)),
        )
    for k in COMPARTMENT_KEYS:
        if k in compartment and not isinstance(compartment[k], list):
            raise EngineError(
                "invalid_compartment",
                "compartment %s.%s must be a list" % (character_id, k),
            )


def _next_superseded_rel(dest, paths):
    base = dest.name + ".superseded"
    candidate = dest.with_name(base)
    n = 2
    while candidate.exists():
        candidate = dest.with_name(dest.name + ".superseded.%s" % n)
        n += 1
    return paths.rel(candidate)


def _weighted_pick(options, weights):
    total = float(sum(weights))
    roll_value = random.random()
    acc = 0.0
    outcome = options[-1]
    for opt, w in zip(options, weights):
        acc += float(w) / total
        if roll_value < acc:
            outcome = opt
            break
    return roll_value, outcome


def _package_count(paths, seg_id):
    pkg_dir = paths.packages(seg_id)
    if not pkg_dir.is_dir():
        return 0
    n = 0
    for p in pkg_dir.iterdir():
        if p.is_file() and p.suffix == ".json" and ".superseded" not in p.name:
            n += 1
    return n


def _unresolved_id(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        if "id" in item:
            return str(item["id"])
        if "text" in item:
            return str(item["text"])
    return json.dumps(item, ensure_ascii=False, sort_keys=True)


def _iter_segment_drives(paths, seg_id):
    comp_dir = paths.compartments(seg_id)
    if not comp_dir.is_dir():
        return
    for cpath in sorted(comp_dir.glob("*.json")):
        try:
            comp = read_json(cpath)
        except EngineError:
            continue
        drives = comp.get("drives") if isinstance(comp, dict) else None
        yield cpath.stem, drives if isinstance(drives, list) else []


def _load_characters_for_work(paths, seg_id, extra=None):
    loaded = {}
    if extra:
        loaded.update(extra)
    for character_id, _drives in _iter_segment_drives(paths, seg_id):
        if character_id in loaded:
            continue
        cpath = paths.character(character_id)
        if cpath.is_file():
            try:
                loaded[character_id] = attach_memory_view(
                    paths, character_id, read_json(cpath)
                )
            except EngineError:
                loaded[character_id] = {}
        else:
            loaded[character_id] = {}
    # Work loads carry effective sensitivity (base + development),
    # the same merge every trajectory computation reads.
    return apply_development(loaded, _load_progression(paths))


def _current_segment_id(world, current):
    if current and current.get("segment_id"):
        return str(current.get("segment_id"))
    if isinstance(world, dict) and world.get("current_segment_id"):
        return str(world.get("current_segment_id"))
    return None


def _drive_provenance_findings(seg_id, character_id, compartment, paths, world, current_seg_id):
    findings = []
    drives = compartment.get("drives") if isinstance(compartment, dict) else None
    if not isinstance(drives, list):
        return findings
    char_path = paths.character(character_id)
    character = {}
    if char_path.is_file():
        try:
            character = attach_memory_view(
                paths, character_id, read_json(char_path)
            )
        except EngineError:
            character = {}
    is_current = current_seg_id is not None and str(seg_id) == str(current_seg_id)
    for i, drive in enumerate(drives):
        if is_legacy_free_text_drive(drive):
            if not is_current:
                continue
            findings.append(
                {
                    "kind": "unresolvable_drive:%s:%s:%s" % (seg_id, character_id, i),
                    "segment_id": str(seg_id),
                    "character_id": str(character_id),
                    "index": i,
                    "detail": "legacy free-text drive in open segment (migrate to sourced shape)",
                }
            )
            continue
        status, reason = classify_drive(drive, character, world, character_id)
        if status == "unresolvable":
            findings.append(
                {
                    "kind": "unresolvable_drive:%s:%s:%s" % (seg_id, character_id, i),
                    "segment_id": str(seg_id),
                    "character_id": str(character_id),
                    "index": i,
                    "detail": reason or "drive source does not resolve",
                }
            )
    return findings
