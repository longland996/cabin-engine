"""Engine-emitted input templates: production shares the validators' source.

Every file an operator hand-authors - a day axis, a segment shell, a
direction, beat records, stimulus, settlement facts, a closing, a
compartment touch, a replan — has a skeleton here, generated from the
same constants the validators enforce. The operator fills semantic
content into an engine skeleton and pre-checks it with `check <kind>`;
vocabulary can never drift between what is printed here and what is
enforced, because both read the constants below.

Operator-facing prose (notes) is content: the engine ships generic
English notes, and a content pack may override them per kind via
<datadir>/templates.json ({"notes": {kind: [line, ...]}}).
"""

from __future__ import annotations

import json
from pathlib import Path

from engine.cockpit import LINE_KEYS, LINE_STATUSES, TOUCH_TRIGGERS, WRITEBACK_KEYS
from engine import config as config_mod
from engine.compute import CLAIM_KEYS, CLAIM_KINDS, shame_act_values, shame_scene_factors, stimulus_rates, subject_forms
from engine.dayrefresh import DISPOSITIONS
from engine.errors import EngineError
from engine.records import PERCEPTIONS, RECORD_TYPES
from engine.replan import REPLAN_RECORD_KEYS, REVIEWED_KEYS
from engine.schema import (
    DAY_STATUSES,
    GRAIN_FIELDS,
    INITIATIVE_RUNGS,
    LOSS_OF_CONTROL_LEVELS,
    NODE_CLASSES,
    SEGMENT_FIELDS,
    STATE_FACTORS_LOWER,
    STATE_FACTORS_RAISE,
    STATE_PARTS,
)
from engine.settle import (
    exposure_sites,
    ACTIVITY_KINDS,
    ANOMALY_TAGS,
    CARE_AUTHENTICITY_VALUES,
    FACT_KEYS,
    FACT_TYPES,
    STANCE_VALUES,
    SUBMISSION_CLAUSES,
)

KINDS = (
    "day-segment", "day", "segment", "direction", "intent", "beats",
    "stimulus", "facts", "closing", "compartment-touch", "replan",
    "rescript", "day_refresh",
)

_PID = "<character id>"
_TIME = "<ISO time, e.g. 2026-11-22T07:00:00+08:00>"


def _protagonist():
    return config_mod.protagonist_id()


def _first(rows, fallback):
    rows = list(rows or [])
    return rows[0] if rows else fallback


def _space_row():
    return {
        "space_id": "<space id>", "name": "<space name>",
        "acoustics": "<sound propagation: who outside can hear>",
        "light": "<lighting>", "sightlines": "<who can see where>",
        "possible_arrivers": [],
        "restorable_disguise": "<restorable cover story, or null>",
        "no_disguise_reason": "<why no cover is available, or null>",
        "exposure_timer": "<exposure timing note>",
        "return_to_deniable_min": 0,
    }


def _witness_row():
    return {
        "character_id": _PID, "presence_mode": "<mode of presence>",
        "perception_range": "<what this person can perceive>",
        "inference_chain": ["<one step from perception to inference>"],
        "reaction_repertoire": ["<plausible reactions of this person>"],
        "suspicion_memory_ref": "<character id:memory:index>",
    }


def _constraint_field():
    return {
        "spaces": [_space_row()],
        "witness_derivations": [_witness_row()],
        "loss_of_control_levels": [
            {"level": level, "price": "<cost of losing control at this level>"}
            for level in LOSS_OF_CONTROL_LEVELS
        ],
    }


def _day_segment():
    return {
        "id": "<segment id, e.g. D1-T1>", "start": _TIME, "end": _TIME,
        "activity": "<activity name (free text)>",
        "activity_kind": ACTIVITY_KINDS[0], "participants": [_PID],
        "node_class": NODE_CLASSES[2], "status": DAY_STATUSES[0],
    }


def _segment_shell():
    return {
        "segment_id": "<segment id, matching the day-axis entry id>",
        "start": _TIME, "end": _TIME,
        "activity": "<activity name (free text)>",
        "activity_kind": ACTIVITY_KINDS[0],
        "environment": "<environment in one line>",
        "participants": [_PID], "status": DAY_STATUSES[0],
        "basis": {
            "seed_pools": [], "candidate_seats": [],
            "constraint_field": _constraint_field(),
            "abc_light_range": [0, 10],
        },
        "state_audit": {"note": "<state self-audit in one line>"},
    }


def _direction():
    return {
        "direction": {
            "limit_analysis": "<ceiling argument in one line (string = legacy; object = structured)>",
            "open": "<open-tier content>", "normal": "<normal-tier content>",
            "conservative": "<conservative-tier content>", "adopted": "open",
            "ceiling_tier": 7,
            "ceiling_route": "<one feasible route to the ceiling tier: actor means + scene physics + cheapest behavior chain; at least 20 chars; a ceiling certificate only, never issued to participants>",
            "mechanism_families": ["<candidate mechanism family 1: sub-space + posture + method family>", "<candidate mechanism family 2>"],
            "abc_columns": {
                "A2": {"b_ceiling": 5, "c_target": 2, "route": "<one feasible route to this A column's ceiling cell, at least 12 chars>"},
                "A1": {"b_ceiling": 6, "c_target": 0, "route": "<ceiling-cell route if the door locks into A1>"},
            },
            "actors": [
                {"actor": "<diced/task actor id>",
                 "abc_columns": {"A2": {"b_ceiling": 3, "c_target": 0, "route": "<this person's ceiling-cell route in this A column, at least 12 chars>"}},
                 "s_ceiling": None, "z_ceiling": None}
            ],
            "next_step_targets": [{"actor": "<participant id>", "outlook_ref": "<their pushed outlook entry id>", "plan": "<how this segment's grain targets meet that next_step>"}],
            "state_analysis": [],
            "state_analysis_note": "<state it when no state factor applies; with factors, delete this key>",
            "forward_selection": 7,
            "grade_rationales": [
                {"grade": g, "passed": g == 7, "rationale": "<rationale for this tier>"}
                for g in range(10, 6, -1)
            ],
            "adversarial_review": {"forward_selection": 7, "exempt": True},
        },
        "grains": [
            {"index": i, "window": "<grain time window>", "target": "<grain target>",
             "abc_target": {"a": "A2", "b": 5, "c": 2}}
            for i in range(1, 6)
        ],
        "segment_class": "multi_escalated", "class_driver": "ignition",
        "tendency_options": [],
        "based_on_inputs": "<checksum returned by assemble-direction-inputs>",
    }


def _intent():
    return {
        "action_segment": "<what I do in this grain>",
        "perceivable": [{"kind": "action", "text": "<publicly observable layer only; relayed only to presence.present>"}],
        "citations": ["<basis: own archive/parameter entries>"],
        "tendency_attempts": [], "basis_refs": [],
        "pushed_response": [{"ref": "<pushed record id>", "disposition": "acted_on", "note": "<how it is advanced / repriced / why not applicable>"}],
        "presence": {"present": [_protagonist(), "<present character id>"], "light_count": 0, "door": "unlocked", "sub_space": "<current sub-space, deletable>"},
        "position": {"location": "<my location/sub-space this grain>", "co_present": ["<ids co-present with me>"]},
        "witness_pricing": [{"witness": "<other diced actor id>", "public_relation": "<public identity relation>", "channel": "<consequence channel>", "basis": "<pricing basis from the public relation>"}],
        "abc_target": {"a": "A2", "b": 5, "c": 2},
    }


def _day_refresh():
    return {
        "character": _PID,
        "date": "<refresh date (the new day, e.g. 2026-12-12)>",
        "absolutes_scanned": True,
        "absolutes_scan": [{
            "claim": "<verbatim absolute claim from psych/reflection>",
            "disposition": "rewritten", "evidence_refs": [],
            "new_text": "<rewritten as a record of past instances (required when rewritten)>",
        }],
        "psych_state_new": None,
        "reflection": {
            "gist": "<gist of this reflection (<=80 chars, required)>",
            "shortfall": [{
                "text": "<where it fell short>",
                "mechanism_family": "<mechanism family>", "channel": "<channel>",
                "coordinate": {"a": "A2", "b": 5, "c": 3},
            }],
            "no_consequence": [{
                "text": "<which behavior ran with no discovery/sanction/cost>",
                "channel": "<channel>", "coordinate": {"a": "A2", "b": 5},
            }],
        },
        "layers": None,
    }


def _score_row():
    return {"base_attitude": 60, "citations": ["<basis>"]}


def _initiative_entry():
    rung = {
        "rung": INITIATIVE_RUNGS[0], "affected": "<affected character id>",
        "scores": {"<character id>": _score_row(),
                   "<affected character id>": _score_row()},
        "pk": [],
    }
    return {
        "participant": "<character id>", "rungs": [rung],
        "arbitration_note": "<optional arbitration rationale; adopted_rung is engine-adjudicated, never filed>",
    }


def _beat_record():
    path = {
        "path_id": "P1",
        "premise_facts": [{"fact": "<fact established at beat start>",
                           "established_at": "segment_start", "ref": "<source>"}],
        "assignments": {"<character id>": "<this character's role in this path>"},
        "mechanism": "<causal mechanism, mechanism-level distinct from other paths>",
        "mechanism_family": "<mechanism family label; must match a direction.mechanism_families candidate>",
        "extent_ladder": [100, 80, 60], "target_b": 5, "reachable_c": 2,
        "actor_landings": [{
            "actor": "<other diced actor id, delete key if none>",
            "target_b": 3, "reachable_c": 0,
            "witnesses": ["<persons actually witnessing this landing, delete key if none>"],
        }],
        "witnesses": ["<persons actually witnessing the main-path landing, delete key if none>"],
        "exclusion_note": None,
        "scores": {"<character id>": _score_row()}, "pk": [],
    }
    return {
        "grain": 1,
        "presence": {"present": [_protagonist(), "<present character id>"],
                     "light_count": 0, "door": "unlocked"},
        "paths": [path],
        "initiative_screening": [_initiative_entry()],
        "shared_knowledge": [
            {"knower": "<knower id>", "actor": "<whose escalated behavior is known>"}
        ],
    }


def _stimulus_fact():
    return {
        "id": "<fact id, e.g. s1>", "type": "stimulus", "subject": _PID,
        "channels": [{"stimulus": "<stimulus kind (rate-table entry)>",
                      "channel": "<channel (sensitivity-table entry)>"}],
        "offset_min": 0, "duration_min": 10, "asleep": False,
        "subject_form": _first(subject_forms(), "<subject form>"), "participants": [_PID],
    }


def _stimulus():
    return {
        "shame_declared_through": 0,
        "facts": [_stimulus_fact()],
        "claims": [{"id": "<claim id, e.g. c1>", "kind": "peak_at",
                    "subject": _PID, "at_min": 0}],
        "shame_events": [{
            "id": "<shame event id, e.g. h1>", "subject": _PID,
            "actor": "<actor id of this beat's top act>", "grain": 1,
            "acts": ["<act items: %s>" % "/".join(sorted(shame_act_values()))],
            "scene": "<scene: %s>" % "/".join(sorted(shame_scene_factors())),
            "perceived": True,
        }],
    }


_FACT_ROW_KEYS = {
    "peak": ("subject", "subject_form", "participants"),
    "close_no_peak": ("subject", "subject_form", "participants"),
    "tease_or_touch": ("subject", "participants"),
    "pleasure_interrupted": ("subject", "participants"),
    "exposure": ("subject", "site", "witnesses", "participants"),
    "anomaly": ("subject",), "anomaly_conclusive": ("subject",),
    "submission": ("from", "to", "grade"),
    "resistance_success": ("from", "to"),
    "sanction_reward": ("from", "to"), "sanction_punishment": ("from", "to"),
    "daily_negative": ("from", "to"),
    "coerced_touch": ("from", "to"), "coerced_deep": ("from", "to"),
    "coerced_complete": ("from", "to"),
    "coerced_supplement": ("from", "to", "grade"),
    "suppression_endured": ("from", "to"), "axis_s_endured": ("from", "to"),
    "stance": ("from", "to", "stance"),
    "shared_positive": ("from", "to"), "physical_intimacy": ("from", "to"),
    "care_or_confide": ("from", "to", "authenticity"),
    "betrayal_or_conflict": ("from", "to"),
    "indirect_clue": ("from", "to"), "direct_witness": ("from", "to"),
    "credible_explanation": ("from", "to"),
    "threat": ("subject", "severity", "deadline"),
    "threat_resolved": ("subject", "threat_id"),
    "stimulus": ("subject", "channels", "duration_min", "offset_min",
                 "asleep", "subject_form", "participants"),
    "anomaly_registration": ("witness", "tag", "fact_ref", "classification", "to"),
}

def _fact_placeholders():
    return {
        "subject": _PID, "from": "<source character id>",
        "to": "<target character id>",
        "subject_form": _first(subject_forms(), "<subject form>"),
        "participants": [_PID], "witnesses": ["<witness character id>"],
        "site": _first(sorted(exposure_sites()), "<exposure site>"),
        "grade": next(iter(SUBMISSION_CLAUSES)),
        "stance": STANCE_VALUES[0], "authenticity": CARE_AUTHENTICITY_VALUES[0],
        "severity": "moderate", "deadline": _TIME, "threat_id": "<threat id>",
        "witness": "<noticer character id>", "tag": ANOMALY_TAGS[0],
        "fact_ref": "<fact source>", "classification": "indirect",
        "channels": [{"stimulus": "<stimulus kind>", "channel": "<channel>"}],
        "duration_min": 10, "offset_min": 0, "asleep": False,
    }



def _fact_row(ftype, index):
    row = {"id": "f%s" % index, "type": ftype}
    for key in _FACT_ROW_KEYS.get(ftype, ("subject",)):
        row[key] = _fact_placeholders()[key]
    if ftype == "coerced_supplement":
        row["grade"] = 2
    return row


def _facts():
    return {
        "segment_id": "<segment id>",
        "facts": [_fact_row(ftype, i + 1) for i, ftype in enumerate(FACT_TYPES)],
    }


def _closing_participant():
    part = {name: "<%s in one line>" % name for name in STATE_PARTS}
    part["psych"] = "<psych: psychological course of this segment (archive only, never a writeback source)>"
    part["state_psych"] = "<current psychological state at close: drives, mood, attitude and calculations, changes left by the experience; state only, no event recap, no numbers, 2-4 sentences. Sole psych_state writeback source>"
    part["clothing"] = "<program-derived from clothing_layers; omit when armed, or match the derivation verbatim>"
    part["clothing_change"] = [{
        "layer": "<%s; omit cell if no change>" % "|".join(config_mod.current().get("clothing_layers") or []),
        "from": "<segment-start item {name,color,features} or null>",
        "to": "<segment-end item {name,color,features} or null>",
        "reason": "<change scene; inner-layer change needs outer change or scene reason>",
    }]
    part["clothing_restored"] = "<true only when an uncovering landing happened and clothing was restored by segment end>"
    part["memory"] = [{"time": _TIME, "text": "<one entry into own memory>"}]
    part["experience_gist"] = "<experience gist (<=80 chars; required for fact-named non-protagonist participants)>"
    part["derivation"] = {
        "conclusion": "<counterpart derivation verdict (fact-named participants only)>",
        "basis": ["<cite own personality entries/parameters>"],
        "account": "<own ledger: gains, losses, concerns>",
        "outlook": {
            "lessons": "<patterns/lessons learned (<=200 chars)>",
            "next_step": {"kind": "next_rung",
                          "text": "<next rung or new form, concretely>"},
            "gist": "<outlook gist (<=80 chars)>",
        },
    }
    return part


def _closing():
    return {
        "participants": {"<character id>": _closing_participant()},
        "segment_end_sync": {"note": "<segment-end sync in one line>"},
        "verification": {"grains_executed": 5, "packages_checked": 0},
        "next_step_review": [{
            "actor": "<character id>", "realized": True,
            "note": "<reconcile all direction.next_step_targets here, never inside a derivation>",
        }],
        "perceived_skeleton": {
            "date": "<absolute date form, e.g. Friday, 18 December 2026>",
            "scene": "<scene in one line>",
            "grains": [{
                "time": "<HH:MM-HH:MM>",
                "protagonist": "<what the protagonist is doing>",
                "actors": [{
                    "who": "<unnamed reference; real name only if recognized, known=true>",
                    "known": False, "pos": "<position relative to the protagonist>",
                    "acts": ["<action in body language>"],
                    "clothing": "<clothing handling: from where to where / covering / restored>",
                }],
                "protagonist_reaction": ["<the protagonist reaction>"],
                "outcome": "<grain outcome, empty string if none>",
            }],
        },
        "unresolved": [],
        "constraint_outcome": {
            "landed_level": LOSS_OF_CONTROL_LEVELS[1],
            "landing_ref": "<landing source>",
            "carryover_refs": ["<segment id:step>"],
        },
        "compartment_writeback": {
            "<character id>": {
                "understanding": "<current understanding>",
                "calculation": "<calculation>",
                "deliberation_lines": [{
                    "id": "<line id>", "topic": "<topic>",
                    "status": LINE_STATUSES[0], "content": "<content>",
                    "updated_at": _TIME, "evidence_refs": [],
                }],
                "models_of_others": [{
                    "character_id": _PID, "model": "<view of the other person>",
                    "evidence": "<basis>", "source": "<source>",
                }],
                "narrative_digest": "<full narrative digest (optional)>",
                "factor_update": {"action": "none"},
                "summary": "<this segment in one line>", "time": _TIME,
            }
        },
    }


def _compartment_touch():
    return {
        "character_id": _PID, "trigger": TOUCH_TRIGGERS[0],
        "summary": "<this exchange in one line>", "time": _TIME,
        "understanding": "<current understanding>",
        "calculation": "<calculation>",
        "deliberation_lines": [{
            "id": "<line id>", "topic": "<topic>", "status": LINE_STATUSES[0],
            "content": "<content>", "updated_at": _TIME, "evidence_refs": [],
        }],
        "models_of_others": [{
            "character_id": _PID, "model": "<view of the other person>",
            "evidence": "<basis>", "source": "<source>",
        }],
        "action_claims": [], "behavior_claims": [],
        "narrative_digest": "<full narrative digest (optional)>",
    }


def _replan():
    record = {}
    for key in REPLAN_RECORD_KEYS:
        if key == "applied_digest":
            continue
        if key == "character_id":
            record[key] = _PID
        elif key == "after_segment":
            record[key] = "<just-closed segment id>"
        elif key == "at":
            record[key] = _TIME
        elif key == "state_ref":
            record[key] = {
                "params_checksum": "<output of the params checksum command>",
                "state_refs": ["<four state sources, exactly 4>"],
            }
        elif key == "reviewed":
            record[key] = [{k: "<value>" for k in REVIEWED_KEYS}]
        elif key == "adjustments":
            record[key] = []
        elif key == "unchanged_note":
            record[key] = "<reason when nothing is adjusted>"
    return record


def _rescript():
    doc = _segment_shell()
    doc["direction"] = _direction()["direction"]
    doc["grains"] = _direction()["grains"]
    doc["steps"] = [{"start": _TIME, "end": _TIME,
                     "action": "<action>", "outcome": "<outcome>"}]
    doc["seed_screening"] = {}
    doc["verification"] = {}
    return doc


_BUILDERS = {
    "day-segment": _day_segment,
    "day": lambda: {"date": "<date, e.g. 2026-11-22>", "version": 0,
                    "segments": [_day_segment()]},
    "segment": _segment_shell, "direction": _direction, "intent": _intent,
    "beats": lambda: [_beat_record()], "stimulus": _stimulus,
    "facts": _facts, "closing": _closing,
    "compartment-touch": _compartment_touch, "replan": _replan,
    "rescript": _rescript, "day_refresh": _day_refresh,
}

def _vocabularies():
    config = config_mod.current()
    return {
        "activity_kind": list(ACTIVITY_KINDS), "node_class": list(NODE_CLASSES),
        "day_status": list(DAY_STATUSES),
        "loss_of_control_levels": list(LOSS_OF_CONTROL_LEVELS),
        "state_factors_lower": list(STATE_FACTORS_LOWER),
        "state_factors_raise": list(STATE_FACTORS_RAISE),
        "fact_types": list(FACT_TYPES), "fact_keys": list(FACT_KEYS),
        "stance_values": list(STANCE_VALUES),
        "submission_grades": list(SUBMISSION_CLAUSES),
        "care_authenticity": list(CARE_AUTHENTICITY_VALUES),
        "exposure_sites": sorted(exposure_sites()),
        "anomaly_tags": list(ANOMALY_TAGS),
        "stimulus_kinds": sorted(stimulus_rates()),
        "channels": sorted((config.get("sensitivity") or {}).keys()),
        "shame_acts": sorted(shame_act_values()),
        "shame_scenes": sorted(shame_scene_factors()),
        "subject_forms": list(subject_forms()),
        "scene_classes": list(config.get("scene_classes") or []),
        "state_inventory": list(config.get("state_inventory") or []),
        "clothing_layers": list(config.get("clothing_layers") or []),
        "claim_kinds": list(CLAIM_KINDS), "claim_keys": list(CLAIM_KEYS),
        "initiative_rungs": list(INITIATIVE_RUNGS),
        "segment_fields": list(SEGMENT_FIELDS), "grain_fields": list(GRAIN_FIELDS),
        "state_parts": list(STATE_PARTS), "line_statuses": list(LINE_STATUSES),
        "line_keys": list(LINE_KEYS), "touch_triggers": list(TOUCH_TRIGGERS),
        "writeback_keys": list(WRITEBACK_KEYS),
        "replan_record_keys": list(REPLAN_RECORD_KEYS),
        "reviewed_keys": list(REVIEWED_KEYS),
        "record_types": list(RECORD_TYPES),
        "pushed_response_dispositions": ["acted_on", "repriced", "not_applicable"],
        "outlook_next_step_kinds": ["next_rung", "new_form"],
        "record_perceptions": list(PERCEPTIONS),
        "absolutes_dispositions": list(DISPOSITIONS),
        "reflection_item_keys": ["shortfall", "no_consequence"],
        "abc_a": ["A1", "A2", "A3"],
        "abc_door": ["locked", "unlocked", "open", "none"],
    }


# Generic mechanism notes. A content pack overrides these per kind via
# <datadir>/templates.json; pack operator rulebooks never ship in code.
_NOTES = {
    "day-segment": [
        "Day-axis entries key on id (not segment_id); status is required.",
        "activity is free text; activity_kind is the enum and drives fatigue rates.",
    ],
    "day": [
        "Adjacent segments abut (previous end = next start) or verify reports axis_gap.",
        "replan_source is maintained by the replan command; never hand-write it.",
    ],
    "segment": [
        "The shell carries no steps / direction / grains: open rejects them as pipeline_bypass.",
        "basis.constraint_field loss_of_control_levels must list all four levels, each {level, price}.",
        "witness_derivations must cover everyone present.",
        "basis.candidate_seats: empty-row pool entries hang only when the shell pre-lists candidate seats; with no seats the pool is not hung and the segment runs daily. Nobody is filled in after ignition.",
        "Presence is bound to ignition in encounter pools: a candidate is on scene only when diced in. Absent candidates are stamped at seed screen and take no further part.",
        "basis.task (user_task): a user-directed escalated segment registers its task in the shell; no ignition die is rolled and the landed degree is not guaranteed.",
    ],
    "direction": [
        "ceiling_tier / ceiling_route are required: grading asks only whether a semantic route can be written for the tier. The route is a ceiling certificate only, never issued to participants.",
        "mechanism_families: at least 2 candidate families. Paths compete on mechanism; degree is computed inside the adopted path, never by splitting one approach into degree variants.",
        "grains: exactly 5. Grain targets state scene/pressure only and must not partition actors; presence emerges from frozen positions.",
        "segment_class: solo, multi_daily, or multi_escalated. A fired escalated seed forces multi_escalated.",
        "class_driver: multi_escalated requires ignition or user_task. Free text opens no escalated channel.",
        "actors: one row per diced/task actor; b_ceiling may not exceed the actor's pool-row b_range. c_target is a goal rung, not a cap.",
        "s_ceiling / z_ceiling: achieved-track ceilings, at most achieved rung + 1. Stage-gated actors' tool rungs are gated by obedience thresholds from dataset config.",
        "next_step_targets: reconcile every structured outlook push against this segment's grain targets.",
    ],
    "intent": [
        "Write only what is inside your own seat: own archive, own parameters, own perception ledger.",
        "With 2+ diced actors, every participant files position; presence aggregates from positions at certification. Intents in one grain are blind-frozen.",
        "pushed_response: answer every mandatory pushed ref in the first grain intent.",
    ],
    "beats": [
        "Only multi_escalated segments file beat records.",
        "One record per grain (1..5); this template shows one.",
        "Path counts by tier: open 3 / normal 2 / conservative 1; later paths exclude earlier ones at mechanism level.",
        "Every path declares a mechanism_family; 2+ paths with fewer than 2 families are rejected as path_mechanism_monopoly.",
        "Scores file base_attitude and citations only; willingness is program-computed.",
        "pk is never filed: all dice are drawn deterministically by the program at certification. Adoption fields are engine-stamped; filed values must match.",
        "Contest / C paving: one contest die per diced actor per beat decides adoption and rung advance. The engine stamps contest rows; do not file them.",
        "initiative_screening: every present non-actor gets a truncated initiative ladder; inaction must be an adjudicated outcome.",
        "actor_groups: 2+ co-present diced actors file one group each instead of top-level paths.",
        "invitations: non-diced present persons join only by invitation; only the invitee may refuse, acceptance is program-diced.",
        "shared_knowledge: co-present actors do not automatically know each other's escalated behavior; knowledge requires a traced witnessed/joint landing or accepted invitation.",
        "s_rung / z_rung: achieved-track landings. Axis-Z beats roll a program wake die; unperceived dormant landings book no shame and earn no insider conversion.",
    ],
    "stimulus": [
        "Stimulus channels derive from landed coordinates via ABC table tags; peak events derive from the pleasure-stock computation. Do not hand-pick channels or file peak claims.",
        "Shame events declare per beat before the next grain certifies. perceived=false events book nothing and never enter a pending ledger.",
    ],
    "facts": [
        "One example row per fact type; file only what actually happened.",
        "Report variables, never numbers: the program computes all deltas by formula.",
        "Coerced-landing facts require a same-direction coerced_execution stance and book only the highest tier per actor per segment (touch +1 / deep +3 / complete +5, never stacked).",
        "Everyone named in facts must be on the segment roster.",
    ],
    "closing": [
        "participants keys must match the segment roster exactly.",
        "derivation is required only for fact-named participants without a cabin; outlook must be the structured {lessons, next_step, gist} object.",
        "experience_gist is required for fact-named non-protagonist participants.",
        "perceived_skeleton: required for escalated segments; only facts the protagonist perceived, unnamed references for unrecognized actors, no coordinate words. The program renders prose memory from it.",
        "verification.grains_executed is 5; packages_checked is participants x 5.",
    ],
    "compartment-touch": [
        "trigger is frontend_exchange or perturbation (first touch creates the cockpit).",
        "narrative_digest is optional; omitted values keep the old digest.",
    ],
    "replan": [
        "applied_digest is engine-computed; never file it.",
        "state_ref.params_checksum comes from the params checksum command; exactly four state sources.",
        "reviewed lists every remaining day-axis segment in order.",
    ],
    "day_refresh": [
        "One refresh per character at the day seam, before the first segment opens.",
        "absolutes_scan is mandatory: every never/forever-style claim gets a disposition.",
        "Fact-named counterparts from yesterday carry a reflection with a mandatory gist.",
        "layers apply to layer characters from dataset config only.",
    ],
    "rescript": [
        "The rescript is a complete segment document based on segment_current; never rebuild from a blank template.",
        "Steps before the boundary must be byte-identical.",
    ],
}


def _pack_notes(datadir):
    """Content-pack note overrides from <datadir>/templates.json."""
    if not datadir:
        return {}
    path = Path(datadir) / "templates.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EngineError("templates_invalid", "templates.json unreadable: %s" % exc)
    notes = doc.get("notes") if isinstance(doc, dict) else None
    if notes is None:
        return {}
    if not isinstance(notes, dict):
        raise EngineError("templates_invalid", "templates.json notes must be an object")
    return {
        str(kind): lines
        for kind, lines in notes.items()
        if isinstance(lines, list) and all(isinstance(x, str) for x in lines)
    }


def run_template(kind, datadir=None):
    """Skeleton, vocabularies and notes for one input kind.

    Notes come from the content pack (<datadir>/templates.json) when it
    overrides the kind; otherwise the generic engine notes ship.
    """
    builder = _BUILDERS.get(kind)
    if builder is None:
        raise EngineError(
            "usage", "template kind must be one of: %s" % ", ".join(KINDS)
        )
    if datadir:
        config_mod.bind(datadir)
    notes = _pack_notes(datadir).get(kind, _NOTES.get(kind, []))
    payload = {
        "kind": kind, "template": builder(),
        "vocabularies": _vocabularies(), "notes": notes,
    }
    return payload, None, None
