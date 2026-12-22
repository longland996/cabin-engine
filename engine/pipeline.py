"""Segment lifecycle pipeline: the state machine every generated
segment must flow through.

A segment's products (screening, direction, grains, derivation
packages, frozen beats, beat records, steps) are produced one stage at
a time, and each stage command consumes only artifacts the engine
itself already holds from the stages before it. The record lives at
work/<segment>/pipeline.json and is created by segment open; a segment
without a record predates the pipeline and keeps the legacy contract.

Stages, in order:

    opened -> screened -> directed -> beaten -> scripted -> closed

- opened:   the shell exists (segment open). The shell may carry
            inputs (state audit, basis, constraint field) but never
            products: steps, direction and grains are refused at the
            door.
- screened: seed screen has run (seed select may follow in-stage).
- directed: segment set-direction has stored direction + grains
            through its own gates.
- beaten:   segment beats has certified the derivation layer: every
            participant holds a derivation package and a frozen beat
            for every grain, and (multi-participant segments) the
            Q34 beat records validate and are stored.
            Multi-participant segments certify one grain per call,
            in grain order: assemble/freeze for grain k requires
            grains before k to be certified, so each grain's
            derivation is built on the earlier grains' adopted
            paths. A perturbation rescript that changes the roster
            or any step at/after its boundary regresses the record
            to screened with a rewalk marker (see regress_for_rewalk);
            the timeline may not resume and the segment may not
            close until the affected grains are re-walked.
- scripted: segment script has installed the steps, written from the
            frozen beats; a filed stimulus document must carry a
            passing compute before steps may be installed.
- closed:   segment close has archived the segment; the closing
            verification numbers are counted by the engine from the
            artifacts it holds, never merely asserted.

Segment classes (V22): the record carries `segment_class`, declared
with the direction: "solo" (one participant), "multi_daily"
(several participants, no escalated drive) or "multi_escalated" (several
participants, escalated drive). Only multi_escalated segments carry Q34
beat records. A multi_daily segment certifies its derivation layer
in one call once every grain is frozen for every participant, like
a solo segment, but its grains still derive strictly in order: an
earlier grain must be frozen for everyone before a later grain may
be derived. A rescript re-walk clears the class with the direction;
the re-walk re-declares it.
"""

from __future__ import annotations

import copy

from engine.errors import EngineError
from engine.store import read_json_optional, relpath

STAGES = ("opened", "screened", "directed", "beaten", "scripted", "closed")


def new_record(segment_id):
    return {
        "segment_id": str(segment_id),
        "stage": "opened",
        "history": [{"seq": 1, "stage": "opened"}],
        "beats_certified": [],
        "segment_class": None,
        "rescripts": 0,
    }


def load_record(paths, segment_id):
    """Return the pipeline record for a segment, or None (legacy)."""
    if not segment_id:
        return None
    record = read_json_optional(paths.work_pipeline(str(segment_id)))
    if isinstance(record, dict) and record.get("stage") in STAGES:
        return record
    return None


def require_stage(paths, segment_id, stages, what):
    """Return the record when one exists and its stage is allowed.

    A missing record means the segment predates the pipeline: the
    legacy contract applies and this returns None. A record at the
    wrong stage is a hard failure: the flow has exactly one outlet
    per stage and this command is not it.
    """
    record = load_record(paths, segment_id)
    if record is None:
        return None
    if record["stage"] not in stages:
        raise EngineError(
            "pipeline_stage",
            "%s requires pipeline stage %s; segment %s is at stage %s"
            % (what, "/".join(stages), segment_id, record["stage"]),
        )
    return record


def advance(tx, paths, segment_id, record, stage, fields=None, drop=()):
    """Move the record to a new stage inside the caller's transaction."""
    if record is None:
        return None
    updated = copy.deepcopy(record)
    updated["stage"] = stage
    if fields:
        updated.update(fields)
    for key in drop:
        updated.pop(key, None)
    updated.setdefault("history", []).append(
        {"seq": len(updated["history"]) + 1, "stage": stage}
    )
    tx.write_json(relpath("work", str(segment_id), "pipeline.json"), updated)
    return updated


def stamp_rescript(tx, paths, segment_id, record):
    """Note a perturbation rescript on a scripted segment's record."""
    if record is None:
        return None
    updated = copy.deepcopy(record)
    updated["rescripts"] = int(updated.get("rescripts") or 0) + 1
    updated.setdefault("history", []).append(
        {"seq": len(updated["history"]) + 1, "stage": "scripted", "note": "rescript"}
    )
    tx.write_json(relpath("work", str(segment_id), "pipeline.json"), updated)
    return updated


def certify_beat(tx, paths, segment_id, record, grain_no, grain_indexes):
    """Record one grain's beat certification (V21 sequential beats).

    The record stays at "directed" until every grain is certified;
    the final certification advances it to "beaten". Returns the
    updated record, or None for a legacy segment (no record).
    """
    if record is None:
        return None
    updated = copy.deepcopy(record)
    certified = [g for g in (updated.get("beats_certified") or [])]
    if grain_no not in certified:
        certified.append(grain_no)
    updated["beats_certified"] = certified
    done = all(g in certified for g in grain_indexes)
    updated["stage"] = "beaten" if done else "directed"
    updated.setdefault("history", []).append(
        {
            "seq": len(updated["history"]) + 1,
            "stage": updated["stage"],
            "note": "beat_certified",
            "grain": grain_no,
        }
    )
    tx.write_json(relpath("work", str(segment_id), "pipeline.json"), updated)
    return updated


def regress_for_rewalk(tx, paths, segment_id, record, rewalk):
    """Regress a scripted record to "screened" for a rescript re-walk.

    The rescript changed the scene's substance, so the direction,
    grains and beat certifications no longer describe the script.
    Kept grains (span ends at or before the rescript boundary) keep
    their certification; every other grain must be re-derived,
    sequentially, before the segment may be scripted again.
    """
    if record is None:
        return None
    updated = copy.deepcopy(record)
    updated["stage"] = "screened"
    updated["rescripts"] = int(updated.get("rescripts") or 0) + 1
    updated["rewalk"] = rewalk
    updated["segment_class"] = None
    updated["beats_certified"] = list(rewalk.get("kept_grains") or [])
    updated.setdefault("history", []).append(
        {"seq": len(updated["history"]) + 1, "stage": "screened", "note": "rewalk"}
    )
    tx.write_json(relpath("work", str(segment_id), "pipeline.json"), updated)
    return updated


def freeze_coverage(paths, current, only_grains=None):
    """List what the derivation layer still lacks for this segment.

    For every participant and every grain of the segment's direction:
    a derivation package (assemble) and a frozen beat (freeze) in that
    participant's compartment. Returns a list of human-readable gaps;
    empty means the layer is complete.
    """
    from engine.schema import segment_grain_indexes

    seg_id = str(current["segment_id"])
    participants = [str(p) for p in current.get("participants") or []]
    # v1.98: absent encounter candidates hold no package and freeze
    # no beat; coverage judges only the present roster.
    basis = current.get("basis") if isinstance(current, dict) else None
    absent = {
        str(x) for x in ((basis or {}).get("absent_candidates") or [])
    }
    participants = [p for p in participants if p not in absent]
    grain_indexes = segment_grain_indexes(current)
    if only_grains is not None:
        grain_indexes = [g for g in grain_indexes if g in only_grains]
    missing = []
    for pid in participants:
        compartment = read_json_optional(paths.compartment(seg_id, pid)) or {}
        frozen = compartment.get("frozen_beats") or []
        frozen_grains = {
            beat.get("grain") for beat in frozen if isinstance(beat, dict)
        }
        for grain_no in grain_indexes:
            if not paths.package(seg_id, pid, grain_no).is_file():
                missing.append("package %s grain %s" % (pid, grain_no))
            if grain_no not in frozen_grains:
                missing.append("frozen beat %s grain %s" % (pid, grain_no))
    return missing
