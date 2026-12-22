"""Protagonist replan of the remaining day axis.

After a segment closes and the protagonist cockpit writeback is the current world,
the protagonist reviews every node still on the axis and may cancel, compress, shift,
or reorder it. The engine checks the Q14(10) class boundaries and, when
a node still carries an open task, the Q36 attempt-soundness window.
A passing record is archived, appended to the protagonist cockpit, and written
through to day.json. An empty adjustment list is a recorded review.
"""

from __future__ import annotations

import copy
import re
from datetime import timedelta

from engine.errors import EngineError
from engine.params import PERSONAL_PARAMS
from engine.schema import (
    NODE_CLASSES,
    STATE_PARTS,
    _memory_ref_resolves,
    appointment_ref_key,
    canonical_json,
    entry_claims_fulfilled,
    nonempty_text,
    parse_iso8601,
    require_list,
    require_object,
)
from engine.store import read_json, read_json_optional, sha256_bytes, sha256_text


ACTIONS = ("cancel", "compress", "shift", "reorder")
# Hard and user-arranged nodes outrank a framework node. Neither can be
# moved, and a framework move must not land on their time.
IMMOVABLE_CLASSES = ("hard", "user")
TERMINAL_APPOINTMENT = ("fulfilled", "unfulfilled", "void")
REPLAN_RECORD_KEYS = (
    "after_segment",
    "at",
    "character_id",
    "state_ref",
    "reviewed",
    "adjustments",
    "unchanged_note",
    "applied_digest",
)
REVIEWED_KEYS = ("id", "node_class", "start", "end", "status", "open_task_ids")
ADJUSTMENT_KEYS = ("node_id", "action", "parameters", "reason", "result")
REASON_KEYS = ("text", "cites")
_CLOCK = re.compile(r"^(\d{2}):(\d{2})$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def replan_record_name(segment_id):
    """Archive file name for the replan that follows `segment_id`."""
    if (
        not isinstance(segment_id, str)
        or not segment_id.strip()
        or segment_id in (".", "..")
        or "/" in segment_id
        or "\\" in segment_id
    ):
        raise EngineError("invalid_replan", "invalid after_segment")
    return "replan_%s.json" % segment_id


def replan_record_rel(segment_id):
    return "archive/%s" % replan_record_name(segment_id)


# Optional record key marking an axis adoption: a replan that re-stamps
# a boundary after perturbation applies rewrote the un-elapsed axis.
ADOPTION_KEY = "axis_adoption"
RECORD_OPTIONAL_KEYS = (ADOPTION_KEY,)


def adoption_record_name(segment_id, perturbation_id):
    """Archive file name for the axis adoption after `segment_id`."""
    replan_record_name(segment_id)
    if (
        not isinstance(perturbation_id, str)
        or not perturbation_id.strip()
        or perturbation_id in (".", "..")
        or "/" in perturbation_id
        or "\\" in perturbation_id
    ):
        raise EngineError("invalid_replan", "invalid perturbation id")
    return "replan_%s_adopt_%s.json" % (segment_id, perturbation_id)


def adoption_record_rel(segment_id, perturbation_id):
    return "archive/%s" % adoption_record_name(segment_id, perturbation_id)


# A plain segment-end replan superseded by a day-boundary seam adoption
# is preserved under this name, next to the seam record that replaced
# it, so the overwrite stays traceable in the archive and the protagonist cockpit.
SUPERSEDED_SUFFIX = "_superseded"


def superseded_record_name(segment_id):
    """Archive file name for the replan a seam adoption superseded."""
    replan_record_name(segment_id)
    return "replan_%s%s.json" % (segment_id, SUPERSEDED_SUFFIX)


def superseded_record_rel(segment_id):
    return "archive/%s" % superseded_record_name(segment_id)


def dataset_is_replan_format(paths, day):
    """True when this day uses node classes or already has a replan record.

    A day with neither is old format: open does not require a replan.
    """
    if isinstance(day, dict):
        for seg in day.get("segments") or []:
            if isinstance(seg, dict) and "node_class" in seg:
                return True
        for trace in day.get("cancelled") or []:
            if not isinstance(trace, dict):
                continue
            if "node_class" in trace:
                return True
            node = trace.get("node")
            if isinstance(node, dict) and "node_class" in node:
                return True
        if isinstance(day.get("replan_source"), dict):
            return True
    archive = paths.archive
    if archive.is_dir() and any(archive.glob("replan_*.json")):
        return True
    return False


def require_prior_replan(paths, day, opening_id):
    """Open gate. New-format days need a replan after the previous close.

    The first segment of the day has no previous elapsed segment, so it
    opens without one. Old-format days are not checked.
    """
    if not dataset_is_replan_format(paths, day):
        return
    previous = _previous_elapsed(day, opening_id)
    if previous is None:
        return
    path = paths.archive / replan_record_name(previous)
    if not path.is_file():
        raise EngineError(
            "replan_missing",
            "no replan record after segment %s" % previous,
        )


def axis_digest(day):
    """Checksum of the axis a replan leaves behind.

    Version, replan_source, and segment status are not part of the
    checksum. Open and close move status without changing the replan.
    Segment order is: a reorder that keeps the same clocks still
    changes the digest.
    """
    segments = []
    cancelled = []
    if isinstance(day, dict):
        for seg in day.get("segments") or []:
            if not isinstance(seg, dict):
                continue
            segments.append(
                {
                    "id": seg.get("id"),
                    "start": seg.get("start"),
                    "end": seg.get("end"),
                    "node_class": seg.get("node_class"),
                }
            )
        for trace in day.get("cancelled") or []:
            if isinstance(trace, dict):
                cancelled.append(trace.get("id"))
    return sha256_text(canonical_json({"cancelled": cancelled, "segments": segments}))


def params_current_checksum(current):
    """SHA-256 of the protagonist's current parameter map."""
    return sha256_text(canonical_json(current if isinstance(current, dict) else {}))


def plan_replan(paths, payload):
    """Validate one replan and return the files to commit.

    Returns `(day, record, cockpit, supersede)`. Nothing is written.
    `supersede` is None, or the trace of the empty segment-end replan
    a day-boundary seam adoption is replacing (see
    `_require_supersedeable`). A boundary miss is
    `replan_out_of_bounds`. A shape or citation miss is
    `invalid_replan`. Either one leaves the caller with nothing to write.
    """
    code = "invalid_replan"
    require_object(payload, "replan", code=code)
    adoption_ids = None
    if ADOPTION_KEY in payload:
        adoption_ids = _validate_adoption_shape(payload.get(ADOPTION_KEY), code)
    if paths.segment_current.exists() and adoption_ids is None:
        raise EngineError("segment_already_open", "a segment is already open")
    required = set(REPLAN_RECORD_KEYS) - {"applied_digest"}
    allowed = required | {ADOPTION_KEY}
    extra = [key for key in payload if key not in allowed]
    missing = [key for key in required if key not in payload]
    if extra or missing:
        raise EngineError(
            code,
            "replan keys must be %s" % ", ".join(sorted(allowed)),
        )
    character_id = nonempty_text(payload.get("character_id"), "character_id", code=code)
    after_segment = nonempty_text(payload.get("after_segment"), "after_segment", code=code)
    at = nonempty_text(payload.get("at"), "at", code=code)
    unchanged_note = nonempty_text(payload.get("unchanged_note"), "unchanged_note", code=code)
    replan_record_name(after_segment)

    day = read_json(paths.day)
    require_object(day, "day.json", code=code)
    segments = require_list(day.get("segments"), "day.json segments", code=code)
    world = read_json(paths.world)
    archive_path = paths.archive / ("segment_%s.json" % after_segment)
    if not archive_path.is_file():
        raise EngineError(code, "segment %s is not archived" % after_segment)
    archived = read_json(archive_path)
    _require_closed_moment(day, archived, world, after_segment, at)

    record_path = paths.archive / replan_record_name(after_segment)
    supersede = None
    if record_path.is_file() and adoption_ids is None:
        supersede = _require_supersedeable(
            paths, record_path, day, archived, world, after_segment, at, payload
        )
        if supersede is None:
            raise EngineError(code, "replan already recorded after %s" % after_segment)

    cockpit = read_cockpit_for_replan(paths, character_id)
    _require_writeback(cockpit, world, after_segment, adoption=adoption_ids is not None)
    participants = [str(pid) for pid in (archived.get("participants") or [])]
    if character_id not in participants:
        raise EngineError(
            code,
            "%s is not a participant of segment %s" % (character_id, after_segment),
        )

    state_ref = _require_state_ref(paths, payload.get("state_ref"), character_id, world)
    remaining = [seg for seg in segments if isinstance(seg, dict) and seg.get("status") != "elapsed"]
    reviewed_ids = _require_reviewed_ids(payload.get("reviewed"), remaining)
    _validate_remaining_nodes(remaining)

    adjustments = require_list(payload.get("adjustments"), "adjustments", code=code)
    adoption_name = None
    if adoption_ids is not None:
        if adjustments:
            raise EngineError(code, "axis adoption takes no adjustments")
        adoption_name = _require_axis_adoption(paths, day, after_segment, adoption_ids)
    working = copy.deepcopy(segments)
    cancelled = copy.deepcopy(day.get("cancelled") or [])
    if not isinstance(cancelled, list):
        raise EngineError(code, "day.json cancelled must be a list")
    stored_adjustments = []
    for index, raw in enumerate(adjustments):
        stored_adjustments.append(
            _apply_one(
                paths,
                working,
                cancelled,
                raw,
                index,
                character_id,
                state_ref,
                at,
                set(reviewed_ids),
                after_segment,
            )
        )

    reviewed = [_reviewed_row(seg) for seg in remaining]
    new_day = copy.deepcopy(day)
    new_day["segments"] = working
    if cancelled:
        new_day["cancelled"] = cancelled
    elif "cancelled" in new_day and not new_day.get("cancelled"):
        new_day.pop("cancelled", None)
    new_day["version"] = int(new_day.get("version") or 0) + 1
    digest = axis_digest(new_day)
    record_rel = replan_record_rel(after_segment)
    if adoption_name is not None:
        record_rel = "archive/%s" % adoption_name
    new_day["replan_source"] = {
        "by": "replan",
        "after_segment": after_segment,
        "at": at,
        "character_id": character_id,
        "record": record_rel,
        "applied_digest": digest,
    }
    record = {
        "after_segment": after_segment,
        "at": at,
        "character_id": character_id,
        "state_ref": state_ref,
        "reviewed": reviewed,
        "adjustments": stored_adjustments,
        "unchanged_note": unchanged_note,
        "applied_digest": digest,
    }
    if adoption_name is not None:
        record[ADOPTION_KEY] = {"perturbations": list(adoption_ids)}
    validate_stored_replan(record, code)
    updated = append_audit_replans(paths, character_id, record)
    return new_day, record, updated, supersede


def read_cockpit_for_replan(paths, character_id):
    """Return the protagonist cockpit, or raise when the writeback file is absent."""
    from engine.cockpit import read_cockpit

    record = read_cockpit(paths, character_id)
    if record is None:
        raise EngineError(
            "invalid_replan",
            "no cockpit for %s; replan follows the cockpit writeback" % character_id,
        )
    return record


def append_audit_replans(paths, character_id, record):
    """Return the audit/replans.json document with `record` appended.

    v1.80: the replan list lives in the cold layer (audit/replans.json),
    not in the protagonist cockpit. On a pre-v1.80 dataset the cockpit's legacy
    `replans` list seeds the audit document. The matching update_log
    row is appended by the caller after commit (see
    `replan_log_entry`).
    """
    from engine.records import read_replans

    existing = read_replans(paths, character_id)
    return {"version": 1, "replans": list(existing) + [copy.deepcopy(record)]}


def replan_log_entry(record):
    """The cold-layer log row a committed replan leaves behind."""
    return {
        "time": record["at"],
        "trigger": "replan",
        "summary": "replan after %s (%s adjustment(s))"
        % (record["after_segment"], len(record["adjustments"])),
    }


def validate_stored_replans(replans, code="invalid_replan"):
    """Shape-check the cockpit's replan list."""
    rows = require_list(replans, "replans", code=code)
    for index, row in enumerate(rows):
        validate_stored_replan(row, code, what="replans[%s]" % index)
    return True


def validate_stored_replan(record, code="invalid_replan", what="replan"):
    """Shape-check one stored replan record."""
    require_object(record, what, code=code)
    extra = [
        key
        for key in record
        if key not in REPLAN_RECORD_KEYS and key not in RECORD_OPTIONAL_KEYS
    ]
    missing = [key for key in REPLAN_RECORD_KEYS if key not in record]
    if extra or missing:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(REPLAN_RECORD_KEYS)))
    if ADOPTION_KEY in record:
        _validate_adoption_shape(record.get(ADOPTION_KEY), code)
    nonempty_text(record.get("after_segment"), "%s.after_segment" % what, code=code)
    nonempty_text(record.get("at"), "%s.at" % what, code=code)
    nonempty_text(record.get("character_id"), "%s.character_id" % what, code=code)
    nonempty_text(record.get("unchanged_note"), "%s.unchanged_note" % what, code=code)
    digest = record.get("applied_digest")
    if not isinstance(digest, str) or not _DIGEST.match(digest):
        raise EngineError(code, "%s.applied_digest must be a sha256 hex" % what)
    _validate_stored_state_ref(record.get("state_ref"), what, code)
    reviewed = require_list(record.get("reviewed"), "%s.reviewed" % what, code=code)
    for index, row in enumerate(reviewed):
        _validate_reviewed_row(row, "%s.reviewed[%s]" % (what, index), code)
    adjustments = require_list(record.get("adjustments"), "%s.adjustments" % what, code=code)
    for index, row in enumerate(adjustments):
        _validate_stored_adjustment(row, "%s.adjustments[%s]" % (what, index), code)
    return True


def replan_findings(paths, day):
    """Consistency of archived replans, the protagonist cockpit, and day.json.

    No replan file, no `replan_source`, and no cancel trace: nothing to
    report. A mismatch is `replan_inconsistent`. Verify stays read-only.
    """
    day = day if isinstance(day, dict) else {}
    loaded = _load_archived_replans(paths)
    source = day.get("replan_source")
    traces = day.get("cancelled")
    if not loaded and not isinstance(source, dict) and not traces:
        return []
    findings = []

    def fail(detail, after_segment=None):
        item = {"kind": "replan_inconsistent", "detail": detail}
        if after_segment:
            item["after_segment"] = after_segment
        findings.append(item)

    archives = []
    for rel, record, err in loaded:
        if err is not None:
            fail("%s: %s" % (rel, err))
            continue
        archives.append((rel, record))

    if isinstance(traces, list):
        pass
    elif traces is not None:
        fail("day.json cancelled must be a list")
        traces = []
    else:
        traces = []

    if archives and not isinstance(source, dict):
        fail("day.json has no replan_source for %s" % archives[-1][0])
        source = None
    if isinstance(source, dict):
        rel = source.get("record")
        matched = None
        for arch_rel, record in archives:
            if arch_rel == rel:
                matched = record
                break
        if matched is None:
            fail("replan_source.record %s is not an archived replan" % rel)
        else:
            if source.get("by") != "replan":
                fail("replan_source.by is not replan", matched.get("after_segment"))
            if source.get("applied_digest") != matched.get("applied_digest"):
                fail(
                    "replan_source.applied_digest does not match %s" % rel,
                    matched.get("after_segment"),
                )
            if source.get("applied_digest") != axis_digest(day):
                fail(
                    "day axis does not match the replan applied_digest",
                    matched.get("after_segment"),
                )
            _finding_adjustments(matched, day, traces, fail)
            _finding_cockpit(paths, matched, archives, fail)

    traced = []
    for index, trace in enumerate(traces):
        if not isinstance(trace, dict):
            fail("cancelled[%s] is not an object" % index)
            continue
        node_id = trace.get("id")
        node = trace.get("node")
        if not isinstance(node, dict) or node.get("id") != node_id:
            fail("cancelled %s has no node trace" % node_id)
        traced.append(node_id)
        if any(isinstance(seg, dict) and seg.get("id") == node_id for seg in day.get("segments") or []):
            fail("cancelled %s is still on the axis" % node_id, trace.get("after_segment"))
    # Cancel traces live in day.json, which the day rollover replaces
    # wholesale: a previous day's cancel legitimately has no trace on
    # the new axis. Only cancels of nodes from the current axis's day
    # (D<day>- prefix) are reconciled against the current traces;
    # ids without a day prefix keep the original whole-history check.
    def day_prefix(node_id):
        match = re.match(r"^(D\d+)-", str(node_id or ""))
        return match.group(1) if match else None

    axis_days = {
        day_prefix(seg.get("id"))
        for seg in day.get("segments") or []
        if isinstance(seg, dict)
    }
    axis_days.discard(None)

    def in_scope(node_id):
        prefix = day_prefix(node_id)
        return prefix is None or not axis_days or prefix in axis_days

    cancel_ids = []
    for _rel, record in archives:
        for adj in record.get("adjustments") or []:
            if isinstance(adj, dict) and adj.get("action") == "cancel":
                if in_scope(adj.get("node_id")):
                    cancel_ids.append(adj.get("node_id"))
    for node_id in cancel_ids:
        if node_id not in traced:
            fail("cancel %s left no trace" % node_id)
    for node_id in traced:
        if in_scope(node_id) and node_id not in cancel_ids:
            fail("cancel trace %s has no replan adjustment" % node_id)
    return findings


def _finding_adjustments(record, day, traces, fail):
    segments = day.get("segments") or []
    by_id = {}
    for seg in segments:
        if isinstance(seg, dict):
            by_id[seg.get("id")] = seg
    traced = {trace.get("id") for trace in traces if isinstance(trace, dict)}
    after = record.get("after_segment")
    adjustments = [adj for adj in record.get("adjustments") or [] if isinstance(adj, dict)]
    # A node may be adjusted in several steps (e.g. shift+compress+shift
    # to shorten from the front); only its final result must match the
    # axis clocks. Intermediate results are chain state, already
    # validated step by step at apply time, and the applied_digest
    # binds the whole final axis.
    last_index = {}
    for index, adj in enumerate(adjustments):
        last_index[adj.get("node_id")] = index
    for index, adj in enumerate(adjustments):
        node_id = adj.get("node_id")
        action = adj.get("action")
        result = adj.get("result") if isinstance(adj.get("result"), dict) else {}
        if action == "cancel":
            if node_id not in traced:
                fail("replan cancel %s is not in day.json cancelled" % node_id, after)
            if node_id in by_id:
                fail("replan cancel %s is still on the axis" % node_id, after)
            continue
        if index != last_index.get(node_id):
            continue
        seg = by_id.get(node_id)
        if seg is None:
            fail("replan %s %s is not on the axis" % (action, node_id), after)
            continue
        if seg.get("start") != result.get("start") or seg.get("end") != result.get("end"):
            fail(
                "replan %s %s does not match the axis clocks" % (action, node_id),
                after,
            )


def _finding_cockpit(paths, latest, archives, fail):
    from engine.cockpit import read_cockpit

    character_id = latest.get("character_id")
    try:
        cockpit = read_cockpit(paths, character_id) if character_id else None
    except EngineError as err:
        fail("cockpit %s: %s" % (character_id, err.detail), latest.get("after_segment"))
        return
    if cockpit is None:
        fail("replan %s has no cockpit" % latest.get("after_segment"), latest.get("after_segment"))
        return
    from engine.records import read_replans

    stored = read_replans(paths, character_id)
    if not isinstance(stored, list):
        fail("stored replans is not a list", latest.get("after_segment"))
        return
    left = [canonical_json(record) for _rel, record in archives]
    right = [canonical_json(record) for record in stored if isinstance(record, dict)]
    if sorted(left) != sorted(right):
        fail(
            "stored replans do not match the archived replan records",
            latest.get("after_segment"),
        )


def _load_archived_replans(paths):
    rows = []
    if not paths.archive.is_dir():
        return rows
    for path in sorted(paths.archive.glob("replan_*.json")):
        if not path.is_file():
            continue
        rel = "archive/%s" % path.name
        try:
            record = read_json(path)
            validate_stored_replan(record, "invalid_replan")
        except EngineError as err:
            rows.append((rel, None, err.detail))
            continue
        rows.append((rel, record, None))
    return rows


def _previous_elapsed(day, opening_id):
    segments = day.get("segments") if isinstance(day, dict) else None
    if not isinstance(segments, list):
        return None
    previous = None
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        if seg.get("id") == opening_id:
            return previous
        if seg.get("status") == "elapsed":
            previous = seg.get("id")
    return None


def _is_day_seam(day, archived, world, after_segment, at):
    """True when this submission is a day-boundary seam adoption.

    The day file was replaced wholesale at the rollover, so the
    previous day's last closed segment is no longer on the axis. The
    seam is a structural property of the live dataset, checkable by
    the engine itself: the new axis has no elapsed segment yet, does
    not contain `after_segment`, starts exactly where the archived
    segment ended, and `at` is that end, which is also the current
    world time. No caller-supplied marker is trusted.
    """
    segments = [seg for seg in day.get("segments") or [] if isinstance(seg, dict)]
    if not segments:
        return False
    if any(seg.get("status") == "elapsed" for seg in segments):
        return False
    if any(seg.get("id") == after_segment for seg in segments):
        return False
    archive_end = archived.get("end") if isinstance(archived, dict) else None
    world_time = world.get("world_time") if isinstance(world, dict) else None
    return (
        at == archive_end
        and at == world_time
        and segments[0].get("start") == archive_end
    )


def _require_supersedeable(paths, record_path, day, archived, world, after_segment, at, payload):
    """Trace of the record a seam adoption may supersede, or None.

    A day-boundary seam adoption stamps the new axis after the
    previous day's last segment. When the closing of that segment
    already filed a plain segment-end replan, the plain record
    occupies the slot and the seam adoption cannot be recorded. The
    seam adoption may supersede that record only when the engine can
    prove from stored state that the existing record is an empty
    segment-end stamp that changed nothing:

    - the new submission is itself a seam adoption (`_is_day_seam`)
      carrying no adjustments;
    - the existing record is shape-valid, is not an adoption record,
      and carries no adjustments and no reviewed rows — reviewed is
      pinned to the remaining axis at filing time, so an empty
      reviewed list proves the segment closed its day and the stamp
      left the axis exactly as it found it;
    - no axis adoption record exists for the same boundary (an
      adoption's digest chain starts from the plain record, so the
      plain record is load-bearing once one exists);
    - the superseded name is still free, so the trace of an earlier
      supersede is never clobbered.

    Anything the engine cannot prove takes the None branch and the
    caller keeps the plain duplicate rejection. Returns a dict with
    the existing record, its canonical digest, and the archive names
    the commit must write.
    """
    if payload.get("adjustments") != []:
        return None
    if not _is_day_seam(day, archived, world, after_segment, at):
        return None
    try:
        existing = read_json(record_path)
        validate_stored_replan(existing, "invalid_replan")
    except EngineError:
        return None
    if not isinstance(existing, dict):
        return None
    if ADOPTION_KEY in existing:
        return None
    if existing.get("adjustments") != [] or existing.get("reviewed") != []:
        return None
    if any(paths.archive.glob("replan_%s_adopt_*.json" % after_segment)):
        return None
    superseded_path = paths.archive / superseded_record_name(after_segment)
    if superseded_path.is_file():
        return None
    return {
        "record": existing,
        "digest": sha256_text(canonical_json(existing)),
        "record_rel": replan_record_rel(after_segment),
        "superseded_rel": superseded_record_rel(after_segment),
    }


def _require_closed_moment(day, archived, world, after_segment, at):
    code = "invalid_replan"
    segments = [seg for seg in day.get("segments") or [] if isinstance(seg, dict)]
    latest = None
    day_end = None
    for seg in segments:
        if seg.get("status") == "elapsed":
            latest = seg.get("id")
            if seg.get("id") == after_segment:
                day_end = seg.get("end")
    archive_end = archived.get("end") if isinstance(archived, dict) else None
    world_time = world.get("world_time") if isinstance(world, dict) else None
    if latest is None and all(seg.get("id") != after_segment for seg in segments):
        # Day-boundary seam: the previous day's last closed segment is
        # no longer on the axis, but it still counts as the closed
        # moment when the seam conditions hold.
        if _is_day_seam(day, archived, world, after_segment, at):
            return
        raise EngineError(code, "replan is due after a closed segment")
    if latest != after_segment:
        raise EngineError(
            code,
            "replan is due after %s" % (latest if latest else "a closed segment"),
        )
    if at != archive_end or at != day_end or at != world_time:
        raise EngineError(
            code,
            "at must be the closed segment end (%s)" % archive_end,
        )


def _validate_adoption_shape(value, code="invalid_replan"):
    """Shape of the `axis_adoption` marker: the perturbations cited.

    Returns the cited perturbation ids, in citation order.
    """
    require_object(value, ADOPTION_KEY, code=code)
    extra = [key for key in value if key != "perturbations"]
    if extra or "perturbations" not in value:
        raise EngineError(code, "%s keys must be perturbations" % ADOPTION_KEY)
    rows = require_list(
        value.get("perturbations"), "%s.perturbations" % ADOPTION_KEY, code=code
    )
    cleaned = []
    for index, pid in enumerate(rows):
        pid = nonempty_text(
            pid, "%s.perturbations[%s]" % (ADOPTION_KEY, index), code=code
        )
        adoption_record_name("adoption", pid)
        if pid in cleaned:
            raise EngineError(code, "duplicate perturbation %s" % pid)
        cleaned.append(pid)
    if not cleaned:
        raise EngineError(code, "%s.perturbations is empty" % ADOPTION_KEY)
    return cleaned


def _applied_day_hash(entry):
    """The day.json SHA-256 a perturbation apply recorded, or None."""
    record = entry.get("applied_in_rescript")
    if not isinstance(record, str):
        return None
    for part in record.split("+"):
        if part.startswith("day:"):
            return part[len("day:"):]
    return None


def _require_axis_adoption(paths, day, after_segment, perturbation_ids):
    """Gate for re-stamping a boundary after perturbation axis writes.

    A perturbation apply may rewrite the un-elapsed axis after the
    boundary was stamped, leaving the stamp's digest behind the live
    axis. Adoption is a fresh stamp of the live axis at the same
    closed moment, allowed only when every axis change since the
    stamp is accounted for by the cited applied perturbations: the
    first one's archived pre-apply day hashes (axis digest) to the
    stamped digest, each later one's archived pre-apply day is
    byte-identical to the previous one's recorded output, and the
    live day.json is byte-identical to the last one's recorded
    output. Elapsed rows must still match their segment archives,
    and an open segment must be the segment that follows the
    boundary. Returns the adoption record's archive file name.
    """
    code = "invalid_replan"
    source = day.get("replan_source") if isinstance(day, dict) else None
    if not isinstance(source, dict) or source.get("after_segment") != after_segment:
        raise EngineError(
            code, "axis adoption needs the replan stamp after %s" % after_segment
        )
    stamped = source.get("applied_digest")
    if axis_digest(day) == stamped:
        raise EngineError(code, "axis already matches the replan stamp; nothing to adopt")
    rel = source.get("record")
    stamped_path = paths.root / rel if isinstance(rel, str) else None
    if stamped_path is None or not stamped_path.is_file():
        raise EngineError(code, "stamped replan record %s is missing" % rel)
    stamped_record = read_json(stamped_path)
    if not isinstance(stamped_record, dict) or stamped_record.get("applied_digest") != stamped:
        raise EngineError(code, "stamped replan record does not carry the source digest")
    segments = [seg for seg in day.get("segments") or [] if isinstance(seg, dict)]
    if paths.segment_current.exists():
        current = read_json(paths.segment_current)
        remaining = [seg for seg in segments if seg.get("status") != "elapsed"]
        if not remaining or current.get("segment_id") != remaining[0].get("id"):
            raise EngineError(
                code, "open segment is not the segment after %s" % after_segment
            )
    for seg in segments:
        if seg.get("status") != "elapsed":
            continue
        archive_path = paths.archive / ("segment_%s.json" % seg.get("id"))
        if not archive_path.is_file():
            raise EngineError(code, "elapsed segment %s is not archived" % seg.get("id"))
        archived = read_json(archive_path)
        if archived.get("start") != seg.get("start") or archived.get("end") != seg.get("end"):
            raise EngineError(
                code, "elapsed segment %s differs from its archive" % seg.get("id")
            )
    doc = read_json(paths.perturbations) if paths.perturbations.is_file() else None
    queue = doc.get("queue") if isinstance(doc, dict) else None
    entries = {}
    if isinstance(queue, list):
        for entry in queue:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                entries[entry["id"]] = entry
    previous_hash = None
    for pid in perturbation_ids:
        entry = entries.get(pid)
        if entry is None:
            raise EngineError(code, "perturbation %s is not in the queue" % pid)
        if entry.get("status") != "applied":
            raise EngineError(
                code, "perturbation %s is %s, not applied" % (pid, entry.get("status"))
            )
        day_hash = _applied_day_hash(entry)
        if day_hash is None:
            raise EngineError(code, "perturbation %s did not replace day.json" % pid)
        archive_path = paths.archive / ("perturbation_%s_day.json" % pid)
        if not archive_path.is_file():
            raise EngineError(code, "perturbation %s day archive is missing" % pid)
        old_bytes = archive_path.read_bytes()
        if previous_hash is None:
            if axis_digest(read_json(archive_path)) != stamped:
                raise EngineError(
                    code, "perturbation %s did not start from the stamped axis" % pid
                )
        elif sha256_bytes(old_bytes) != previous_hash:
            raise EngineError(
                code, "perturbation %s does not continue the axis chain" % pid
            )
        previous_hash = day_hash
    if sha256_bytes(paths.day.read_bytes()) != previous_hash:
        raise EngineError(code, "day.json is not the last cited perturbation's output")
    name = adoption_record_name(after_segment, perturbation_ids[-1])
    if (paths.archive / name).is_file():
        raise EngineError(code, "axis adoption already recorded after %s" % after_segment)
    return name


def _require_writeback(cockpit, world, after_segment, adoption=False):
    situation = cockpit.get("current_situation") if isinstance(cockpit, dict) else None
    version = world.get("version") if isinstance(world, dict) else None
    if not isinstance(situation, dict) or situation.get("as_of_world_version") != version:
        raise EngineError(
            "invalid_replan",
            "cockpit writeback for %s is not the current world" % after_segment,
        )
    if adoption:
        # An axis adoption re-stamps a boundary after a stop adjustment.
        # The adjustment's own compartment touch rebinds the protagonist fact refs
        # to the perturbation exchange, superseding the closed
        # segment's archive ref; the adoption rests on the
        # perturbation reconciliation, so only the writeback's
        # currency (checked above) is required of the cockpit.
        return
    for ref in situation.get("fact_refs") or []:
        if (
            isinstance(ref, dict)
            and ref.get("kind") == "segment_archive"
            and ref.get("segment_id") == after_segment
        ):
            return
    raise EngineError(
        "invalid_replan",
        "cockpit writeback has no archive ref for %s" % after_segment,
    )


def _require_state_ref(paths, state_ref, character_id, world):
    code = "invalid_replan"
    require_object(state_ref, "state_ref", code=code)
    extra = [key for key in state_ref if key not in ("params_checksum", "state_refs")]
    missing = [key for key in ("params_checksum", "state_refs") if key not in state_ref]
    if extra or missing:
        raise EngineError(code, "state_ref keys must be params_checksum, state_refs")
    params_path = paths.params_state(character_id)
    if not params_path.is_file():
        raise EngineError(code, "params/%s.json is missing" % character_id)
    state = read_json(params_path)
    current = state.get("current") if isinstance(state, dict) else None
    if not isinstance(current, dict):
        raise EngineError(code, "params/%s.json has no current" % character_id)
    expect = params_current_checksum(current)
    got = state_ref.get("params_checksum")
    if got != expect:
        raise EngineError(code, "params_checksum does not match current values")
    refs = require_list(state_ref.get("state_refs"), "state_refs", code=code)
    if len(refs) != len(STATE_PARTS):
        raise EngineError(code, "state_refs must name the four state parts")
    chars = world.get("characters") if isinstance(world, dict) else None
    summary = chars.get(character_id) if isinstance(chars, dict) else None
    if not isinstance(summary, dict):
        raise EngineError(code, "world has no state for %s" % character_id)
    seen = []
    cleaned = []
    for index, ref in enumerate(refs):
        label = "state_refs[%s]" % index
        require_object(ref, label, code=code)
        if [key for key in ref if key not in ("character_id", "part", "digest")]:
            raise EngineError(code, "%s keys must be character_id, part, digest" % label)
        if ref.get("character_id") != character_id:
            raise EngineError(code, "%s is not %s" % (label, character_id))
        part = ref.get("part")
        if part not in STATE_PARTS:
            raise EngineError(code, "%s.part is not a state part" % label)
        if part in seen:
            raise EngineError(code, "duplicate state ref %s" % part)
        seen.append(part)
        text = summary.get(part)
        digest = sha256_text(text) if isinstance(text, str) else None
        if ref.get("digest") != digest:
            raise EngineError(code, "%s digest does not match world %s" % (label, part))
        cleaned.append(
            {"character_id": character_id, "part": part, "digest": digest}
        )
    if set(seen) != set(STATE_PARTS):
        raise EngineError(code, "state_refs must name psych, physio, clothing, situation")
    return {"params_checksum": expect, "state_refs": cleaned}


def _validate_stored_state_ref(state_ref, what, code):
    require_object(state_ref, "%s.state_ref" % what, code=code)
    checksum = state_ref.get("params_checksum")
    if not isinstance(checksum, str) or not _DIGEST.match(checksum):
        raise EngineError(code, "%s.params_checksum must be a sha256 hex" % what)
    refs = require_list(state_ref.get("state_refs"), "%s.state_refs" % what, code=code)
    if len(refs) != len(STATE_PARTS):
        raise EngineError(code, "%s.state_refs must name the four state parts" % what)


def _require_reviewed_ids(reviewed, remaining):
    code = "invalid_replan"
    rows = require_list(reviewed, "reviewed", code=code)
    ids = []
    for index, row in enumerate(rows):
        if isinstance(row, str):
            node_id = row
        elif isinstance(row, dict) and isinstance(row.get("id"), str):
            node_id = row["id"]
        else:
            raise EngineError(code, "reviewed[%s] must be a node id" % index)
        if not node_id.strip():
            raise EngineError(code, "reviewed[%s] is empty" % index)
        ids.append(node_id)
    expect = [seg.get("id") for seg in remaining]
    if ids != expect:
        raise EngineError(
            code,
            "reviewed must be the remaining nodes in axis order: %s" % ", ".join(str(i) for i in expect),
        )
    return ids


def _validate_remaining_nodes(remaining):
    seen = []
    for seg in remaining:
        node_id = seg.get("id")
        if node_id in seen:
            raise EngineError("invalid_replan", "duplicate node %s" % node_id)
        seen.append(node_id)
        kind = seg.get("node_class")
        if kind not in NODE_CLASSES:
            raise EngineError(
                "invalid_replan",
                "node %s node_class must be %s" % (node_id, ", ".join(NODE_CLASSES)),
            )
        _open_tasks(seg, "invalid_replan")


def _reviewed_row(seg):
    tasks = _open_tasks(seg, "invalid_replan")
    return {
        "id": seg.get("id"),
        "node_class": seg.get("node_class"),
        "start": seg.get("start"),
        "end": seg.get("end"),
        "status": seg.get("status"),
        "open_task_ids": [task["task_id"] for task in tasks],
    }


def _validate_reviewed_row(row, what, code):
    require_object(row, what, code=code)
    extra = [key for key in row if key not in REVIEWED_KEYS]
    missing = [key for key in REVIEWED_KEYS if key not in row]
    if extra or missing:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(REVIEWED_KEYS)))
    if row.get("node_class") not in NODE_CLASSES:
        raise EngineError(code, "%s.node_class is not a node class" % what)
    require_list(row.get("open_task_ids"), "%s.open_task_ids" % what, code=code)


def _apply_one(
    paths, segments, cancelled, raw, index, character_id, state_ref, at, reviewed_ids, after_segment
):
    code = "invalid_replan"
    label = "adjustments[%s]" % index
    require_object(raw, label, code=code)
    allowed = set(ADJUSTMENT_KEYS) - {"result"} | {"release_evidence"}
    extra = [key for key in raw if key not in allowed]
    missing = [key for key in ("node_id", "action", "parameters", "reason") if key not in raw]
    if extra or missing:
        raise EngineError(code, "%s keys must be node_id, action, parameters, reason" % label)
    node_id = nonempty_text(raw.get("node_id"), "%s.node_id" % label, code=code)
    action = raw.get("action")
    if action not in ACTIONS:
        raise EngineError(code, "%s.action must be %s" % (label, ", ".join(ACTIONS)))
    if node_id not in reviewed_ids:
        raise EngineError(code, "%s names %s which was not reviewed" % (label, node_id))
    parameters = require_object(raw.get("parameters"), "%s.parameters" % label, code=code)
    reason = _require_reason(raw.get("reason"), state_ref, paths, character_id, "%s.reason" % label)
    idx = _remaining_index(segments, node_id)
    if idx is None:
        raise EngineError(code, "node %s is not on the remaining axis" % node_id)
    node = segments[idx]
    blocker = _immovable_reason(paths, node, character_id)
    if blocker is not None:
        raise EngineError(
            "replan_out_of_bounds",
            "node %s is %s; no replan action is allowed" % (node_id, blocker),
        )
    evidence = raw.get("release_evidence")
    if action in ("cancel", "compress") and node.get("node_class") == "framework":
        _require_release(paths, evidence, node_id)
    elif evidence is not None:
        raise EngineError(code, "%s.release_evidence is only for a framework cancel or compress" % label)
    tasks = _open_tasks(node, code)
    if tasks and action == "cancel":
        raise EngineError(
            "replan_out_of_bounds",
            "node %s has an open task; cancel is not allowed" % node_id,
        )
    if action == "cancel":
        if parameters:
            raise EngineError(code, "%s.parameters must be empty for cancel" % label)
        removed = segments.pop(idx)
        cancelled.append(
            {
                "id": node_id,
                "action": "cancel",
                "after_segment": after_segment,
                "at": at,
                "reason": reason,
                "node": removed,
            }
        )
        return _stored_adjustment(
            node_id, action, {}, reason, {"removed": True}, evidence=evidence
        )

    new_start, new_end, cleaned = _new_window(node, action, parameters, label)
    if action == "reorder":
        neighbor_id = cleaned.get("before") or cleaned.get("after")
        if _remaining_index(segments, neighbor_id) is None:
            raise EngineError(
                "invalid_replan",
                "reorder neighbor %s is not on the remaining axis" % neighbor_id,
            )
    if tasks:
        _require_task_window(node, tasks, new_start, new_end, parameters)
        if "window_attrs" in parameters:
            _write_window_attrs(node, parameters["window_attrs"])
    _assert_not_before(at, new_start, node_id)
    before_ids = [seg.get("id") for seg in segments if seg.get("status") != "elapsed"]
    node["start"] = new_start
    node["end"] = new_end
    _sort_remaining(segments)
    _assert_no_overlap(segments)
    if action == "reorder":
        _assert_neighbor(segments, node_id, cleaned)
        _assert_order_changed(before_ids, segments)
    return _stored_adjustment(
        node_id,
        action,
        cleaned,
        reason,
        {"start": new_start, "end": new_end},
        evidence=evidence if action in ("cancel", "compress") else None,
    )


def _stored_adjustment(node_id, action, parameters, reason, result, evidence):
    row = {
        "node_id": node_id,
        "action": action,
        "parameters": parameters,
        "reason": reason,
        "result": result,
    }
    if evidence is not None:
        row["release_evidence"] = evidence
    return row


def _require_reason(reason, state_ref, paths, character_id, what):
    code = "invalid_replan"
    require_object(reason, what, code=code)
    extra = [key for key in reason if key not in REASON_KEYS]
    missing = [key for key in REASON_KEYS if key not in reason]
    if extra or missing:
        raise EngineError(code, "%s keys must be text, cites" % what)
    text = nonempty_text(reason.get("text"), "%s.text" % what, code=code)
    cites = require_list(reason.get("cites"), "%s.cites" % what, code=code)
    if not cites:
        raise EngineError(code, "%s.cites is empty" % what)
    params_path = paths.params_state(character_id)
    current = {}
    if params_path.is_file():
        state = read_json(params_path)
        if isinstance(state, dict) and isinstance(state.get("current"), dict):
            current = state["current"]
    parts = {}
    for ref in state_ref.get("state_refs") or []:
        parts[ref.get("part")] = ref.get("digest")
    cleaned = []
    for index, cite in enumerate(cites):
        label = "%s.cites[%s]" % (what, index)
        require_object(cite, label, code=code)
        kind = cite.get("kind")
        if kind == "param":
            if [key for key in cite if key not in ("kind", "parameter", "value")]:
                raise EngineError(code, "%s keys must be kind, parameter, value" % label)
            parameter = cite.get("parameter")
            if parameter not in PERSONAL_PARAMS:
                raise EngineError(code, "%s.parameter is not a personal param" % label)
            value = cite.get("value")
            if type(value) is not int or current.get(parameter) != value:
                raise EngineError(
                    code,
                    "%s does not cite the current value of %s" % (label, parameter),
                )
            cleaned.append({"kind": "param", "parameter": parameter, "value": value})
            continue
        if kind == "state":
            if [key for key in cite if key not in ("kind", "part")]:
                raise EngineError(code, "%s keys must be kind, part" % label)
            part = cite.get("part")
            if part not in STATE_PARTS or part not in parts:
                raise EngineError(code, "%s.part is not one of the protagonist state parts" % label)
            cleaned.append({"kind": "state", "part": part})
            continue
        raise EngineError(code, "%s.kind must be param or state" % label)
    return {"text": text, "cites": cleaned}


def _immovable_reason(paths, node, character_id):
    kind = node.get("node_class")
    if kind == "hard":
        return "a hard node"
    if kind == "user":
        return "a user-arranged node"
    if kind == "framework":
        hardened = _hardened_detail(paths, node, character_id)
        if hardened:
            return "a framework node hardened to a hard node (%s)" % hardened
    return None


def _hardened_detail(paths, node, character_id):
    """Q14(10) conditions that make a framework node count as hard.

    A participant who depends on the protagonist presence, or a linked appointment
    that is still open, hardens the node. Prose does not.
    """
    reasons = []
    for pid in node.get("participants") or []:
        pid = str(pid)
        if pid == character_id:
            continue
        path = paths.character(pid)
        if not path.is_file():
            continue
        character = read_json(path)
        if isinstance(character, dict) and character.get("depends_on_presence") is True:
            reasons.append("%s depends on the protagonist presence" % pid)
    links = node.get("appointment_ids")
    if links is None:
        return "; ".join(reasons)
    if not isinstance(links, list) or not links:
        raise EngineError("invalid_replan", "node %s appointment_ids must be a non-empty list" % node.get("id"))
    for key in links:
        if not isinstance(key, str) or not key.strip():
            raise EngineError("invalid_replan", "node %s appointment_ids has an empty id" % node.get("id"))
        if _appointment_still_open(paths, key):
            reasons.append("appointment %s is still open" % key)
    return "; ".join(reasons)


def _appointment_still_open(paths, key):
    doc = read_json_optional(paths.appointments)
    rows = doc.get("appointments") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return True
    for index, entry in enumerate(rows):
        if not isinstance(entry, dict):
            continue
        if appointment_ref_key(entry, index) != key:
            continue
        status = entry.get("fulfilment_status")
        if status in TERMINAL_APPOINTMENT or entry_claims_fulfilled(entry):
            return False
        return True
    return True


def _require_release(paths, evidence, node_id):
    if not isinstance(evidence, list) or not evidence:
        raise EngineError(
            "replan_out_of_bounds",
            "framework node %s needs release evidence for cancel or compress" % node_id,
        )
    for index, item in enumerate(evidence):
        if not isinstance(item, dict):
            raise EngineError("invalid_replan", "release_evidence[%s] must be an object" % index)
        kind = item.get("kind")
        if kind == "notified":
            _require_notified(paths, item, index)
            continue
        if kind == "independent":
            _require_independent(paths, item, index)
            continue
        raise EngineError(
            "invalid_replan",
            "release_evidence[%s].kind must be notified or independent" % index,
        )


def _require_notified(paths, item, index):
    code = "invalid_replan"
    allowed = ("kind", "character_id", "memory_ref")
    if [key for key in item if key not in allowed]:
        raise EngineError(code, "release_evidence[%s] keys must be kind, character_id, memory_ref" % index)
    character_id = nonempty_text(
        item.get("character_id"),
        "release_evidence[%s].character_id" % index,
        code=code,
    )
    memory_ref = nonempty_text(
        item.get("memory_ref"),
        "release_evidence[%s].memory_ref" % index,
        code=code,
    )
    path = paths.character(character_id)
    if not path.is_file():
        raise EngineError(
            "replan_out_of_bounds",
            "notified evidence %s has no character file" % character_id,
        )
    character = read_json(path)
    if isinstance(character, dict) and character.get("records"):
        # v1.80: memory lives in the record store; resolve against
        # its derived view (append-only order keeps indices stable).
        from engine import records as _records

        character = _records.attach_memory_view(paths, character_id, character)
    memory = character.get("memory") if isinstance(character, dict) else None
    if not isinstance(memory, list) or not _memory_ref_resolves(memory_ref, memory):
        raise EngineError(
            "replan_out_of_bounds",
            "notified evidence %s memory %s does not resolve" % (character_id, memory_ref),
        )


def _require_independent(paths, item, index):
    code = "invalid_replan"
    if [key for key in item if key not in ("kind", "character_id")]:
        raise EngineError(code, "release_evidence[%s] keys must be kind, character_id" % index)
    character_id = nonempty_text(
        item.get("character_id"),
        "release_evidence[%s].character_id" % index,
        code=code,
    )
    path = paths.character(character_id)
    if not path.is_file():
        raise EngineError(
            "replan_out_of_bounds",
            "independent evidence %s has no character file" % character_id,
        )
    character = read_json(path)
    flag = character.get("depends_on_presence") if isinstance(character, dict) else None
    if flag is not None and type(flag) is not bool:
        raise EngineError(code, "%s depends_on_presence must be a boolean" % character_id)
    if flag is True:
        raise EngineError(
            "replan_out_of_bounds",
            "%s depends on the protagonist presence" % character_id,
        )


def _open_tasks(node, code):
    if "tasks" not in node:
        return []
    tasks = node.get("tasks")
    rows = require_list(tasks, "node %s tasks" % node.get("id"), code=code)
    opened = []
    seen = []
    for index, task in enumerate(rows):
        label = "node %s tasks[%s]" % (node.get("id"), index)
        require_object(task, label, code=code)
        task_id = nonempty_text(task.get("task_id"), "%s.task_id" % label, code=code)
        if task_id in seen:
            raise EngineError(code, "duplicate task %s" % task_id)
        seen.append(task_id)
        status = task.get("status")
        if status not in ("open", "done"):
            raise EngineError(code, "%s.status must be open or done" % label)
        if status == "open":
            opened.append(task)
    return opened


def _new_window(node, action, parameters, label):
    code = "invalid_replan"
    old_start = node.get("start")
    old_end = node.get("end")
    old = interval_of(old_start, old_end)
    if action == "compress":
        # Compress shortens the node; the start may move later
        # (front-shortening, e.g. a prolong eats the node's head)
        # but never earlier.
        new_start = parameters.get("start", old_start)
        start_span = interval_of(new_start, old_end)
        if old is None or start_span is None or not _same_kind(old, start_span):
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % node.get("id"),
            )
        if start_span[1] < old[1]:
            raise EngineError(code, "%s compress must not move the start earlier" % label)
        if "duration_min" in parameters:
            duration = parameters.get("duration_min")
            if type(duration) is not int or duration < 1:
                raise EngineError(code, "%s.duration_min must be a positive integer" % label)
            new_end = end_from_duration(new_start, duration)
            if new_end is None:
                raise EngineError(
                    "replan_out_of_bounds",
                    "node %s window cannot be computed" % node.get("id"),
                )
            if "end" in parameters and parameters.get("end") != new_end:
                raise EngineError(code, "%s end does not match duration_min" % label)
        elif "end" in parameters:
            new_end = parameters.get("end")
        elif new_start != old_start:
            new_end = old_end
        else:
            raise EngineError(code, "%s compress needs duration_min or end" % label)
        cleaned = {"end": new_end}
        if new_start != old_start:
            cleaned = {"start": new_start, "end": new_end}
        if "duration_min" in parameters:
            cleaned["duration_min"] = parameters["duration_min"]
        span = interval_of(new_start, new_end)
        if old is None or span is None:
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % node.get("id"),
            )
        if _same_kind(old, span) and span[2] - span[1] >= old[2] - old[1]:
            raise EngineError(code, "%s compress did not shorten the node" % label)
        return new_start, new_end, cleaned
    if action == "shift":
        new_start = parameters.get("start")
        new_end = parameters.get("end")
        extra = [key for key in parameters if key not in ("start", "end", "window_attrs")]
        if extra or "start" not in parameters or "end" not in parameters:
            raise EngineError(code, "%s shift needs start and end" % label)
        span = interval_of(new_start, new_end)
        if old is None or span is None or not _same_kind(old, span):
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % node.get("id"),
            )
        if (span[2] - span[1]) != (old[2] - old[1]):
            raise EngineError(code, "%s shift must keep the duration" % label)
        if new_start == old_start and new_end == old_end:
            raise EngineError(code, "%s shift did not move the node" % label)
        return new_start, new_end, {"start": new_start, "end": new_end}
    if action == "reorder":
        new_start = parameters.get("start")
        new_end = parameters.get("end")
        before = parameters.get("before")
        after = parameters.get("after")
        extra = [
            key
            for key in parameters
            if key not in ("start", "end", "before", "after", "window_attrs")
        ]
        if extra or "start" not in parameters or "end" not in parameters:
            raise EngineError(code, "%s reorder needs start, end, and before or after" % label)
        if (before is None) == (after is None):
            raise EngineError(code, "%s reorder needs exactly one of before or after" % label)
        neighbor = before if before is not None else after
        if not isinstance(neighbor, str) or not neighbor.strip() or neighbor == node.get("id"):
            raise EngineError(code, "%s reorder neighbor is empty" % label)
        span = interval_of(new_start, new_end)
        if span is None:
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % node.get("id"),
            )
        cleaned = {"start": new_start, "end": new_end}
        if before is not None:
            cleaned["before"] = before
        else:
            cleaned["after"] = after
        return new_start, new_end, cleaned
    raise EngineError(code, "%s.action is not a time change" % label)


def _require_task_window(node, tasks, start, end, parameters):
    """Q36 attempt soundness for the window this action would leave.

    The method must produce the completion condition, the window must
    carry every attribute the method needs, and the window must be at
    least as long as the method's minutes. A miss, or a window the
    engine cannot compute, is `replan_out_of_bounds`.
    """
    span = interval_of(start, end)
    if span is None:
        raise EngineError(
            "replan_out_of_bounds",
            "node %s task window cannot be computed" % node.get("id"),
        )
    duration = span[2] - span[1]
    override = parameters.get("window_attrs") if isinstance(parameters, dict) else None
    for task in tasks:
        task_id = task.get("task_id")
        requires = task.get("requires_min")
        if type(requires) is not int or requires < 1:
            raise EngineError(
                "replan_out_of_bounds",
                "task %s requires_min cannot be checked" % task_id,
            )
        completion = task.get("completion")
        produces = task.get("produces")
        if (
            not isinstance(completion, str)
            or not completion.strip()
            or completion != produces
        ):
            raise EngineError(
                "replan_out_of_bounds",
                "task %s method does not produce its completion" % task_id,
            )
        needs = task.get("method_needs")
        attrs = override if override is not None else task.get("window_attrs")
        if not _string_list(needs) or not _string_list(attrs):
            raise EngineError(
                "replan_out_of_bounds",
                "task %s window attributes cannot be checked" % task_id,
            )
        if not set(needs) <= set(attrs):
            raise EngineError(
                "replan_out_of_bounds",
                "task %s window does not match the method" % task_id,
            )
        if duration < requires:
            raise EngineError(
                "replan_out_of_bounds",
                "task %s needs %s min, window is %s" % (task_id, requires, duration),
            )


def _write_window_attrs(node, attrs):
    if not _string_list(attrs):
        raise EngineError("invalid_replan", "window_attrs must be a list of strings")
    for task in node.get("tasks") or []:
        if isinstance(task, dict) and task.get("status") == "open":
            task["window_attrs"] = list(attrs)


def _string_list(value):
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(item, str) and item.strip() for item in value)
    )


def _assert_not_before(at, start, node_id):
    bound = _point(at)
    begin = _point(start)
    if bound is None or begin is None or bound[0] != begin[0]:
        return
    if begin[1] < bound[1]:
        raise EngineError(
            "replan_out_of_bounds",
            "node %s starts before %s" % (node_id, at),
        )


def _sort_remaining(segments):
    elapsed = [seg for seg in segments if seg.get("status") == "elapsed"]
    movable = [seg for seg in segments if seg.get("status") != "elapsed"]
    keyed = []
    for seg in movable:
        span = interval_of(seg.get("start"), seg.get("end"))
        if span is None:
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % seg.get("id"),
            )
        keyed.append((span, seg))
    if any(keyed[i][0][0] != keyed[0][0][0] for i in range(len(keyed))):
        raise EngineError("replan_out_of_bounds", "remaining windows are not comparable")
    starts = [item[0][1] for item in keyed]
    if len(starts) != len(set(starts)):
        raise EngineError("replan_out_of_bounds", "two remaining nodes start at the same time")
    keyed.sort(key=lambda item: item[0][1])
    segments[:] = elapsed + [item[1] for item in keyed]


def _assert_neighbor(segments, node_id, cleaned):
    neighbor_id = cleaned.get("before") or cleaned.get("after")
    ids = [seg.get("id") for seg in segments if seg.get("status") != "elapsed"]
    if node_id not in ids or neighbor_id not in ids:
        raise EngineError("replan_out_of_bounds", "reorder lost %s" % node_id)
    node_at = ids.index(node_id)
    neighbor_at = ids.index(neighbor_id)
    if "before" in cleaned and node_at + 1 != neighbor_at:
        raise EngineError(
            "replan_out_of_bounds",
            "reorder does not place %s before %s" % (node_id, neighbor_id),
        )
    if "after" in cleaned and neighbor_at + 1 != node_at:
        raise EngineError(
            "replan_out_of_bounds",
            "reorder does not place %s after %s" % (node_id, neighbor_id),
        )


def _assert_order_changed(before_ids, segments):
    now = [seg.get("id") for seg in segments if seg.get("status") != "elapsed"]
    if list(before_ids) == now:
        raise EngineError("invalid_replan", "reorder did not change the remaining order")


def _assert_no_overlap(segments):
    rows = []
    for seg in segments:
        if seg.get("status") == "elapsed":
            continue
        span = interval_of(seg.get("start"), seg.get("end"))
        if span is None:
            raise EngineError(
                "replan_out_of_bounds",
                "node %s window cannot be computed" % seg.get("id"),
            )
        rows.append((seg, span))
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            left, right = rows[i], rows[j]
            flag = _overlaps(left[1], right[1])
            if flag is None:
                raise EngineError("replan_out_of_bounds", "remaining windows are not comparable")
            if flag:
                raise EngineError(
                    "replan_out_of_bounds",
                    _overlap_detail(left[0], right[0]),
                )


def _overlap_detail(left, right):
    pair = {left.get("node_class"), right.get("node_class")}
    if "framework" in pair and "hard" in pair:
        framework = left if left.get("node_class") == "framework" else right
        hard = right if framework is left else left
        return "framework node %s conflicts with hard node %s" % (
            framework.get("id"),
            hard.get("id"),
        )
    if "user" in pair:
        return "node %s overlaps user-arranged node %s" % (left.get("id"), right.get("id"))
    return "node %s overlaps node %s" % (left.get("id"), right.get("id"))


def _remaining_index(segments, node_id):
    for index, seg in enumerate(segments):
        if seg.get("id") == node_id and seg.get("status") != "elapsed":
            return index
    return None


def _validate_stored_adjustment(row, what, code):
    require_object(row, what, code=code)
    allowed = set(ADJUSTMENT_KEYS)
    if "release_evidence" in row:
        allowed.add("release_evidence")
    extra = [key for key in row if key not in allowed]
    missing = [key for key in ADJUSTMENT_KEYS if key not in row]
    if extra or missing:
        raise EngineError(code, "%s keys must be %s" % (what, ", ".join(ADJUSTMENT_KEYS)))
    if row.get("action") not in ACTIONS:
        raise EngineError(code, "%s.action is not a replan action" % what)
    require_object(row.get("parameters"), "%s.parameters" % what, code=code)
    require_object(row.get("reason"), "%s.reason" % what, code=code)
    nonempty_text(row["reason"].get("text"), "%s.reason.text" % what, code=code)
    cites = require_list(row["reason"].get("cites"), "%s.reason.cites" % what, code=code)
    if not cites:
        raise EngineError(code, "%s.reason.cites is empty" % what)
    result = require_object(row.get("result"), "%s.result" % what, code=code)
    if row.get("action") == "cancel":
        if result.get("removed") is not True:
            raise EngineError(code, "%s.result.removed must be true" % what)
    else:
        nonempty_text(result.get("start"), "%s.result.start" % what, code=code)
        nonempty_text(result.get("end"), "%s.result.end" % what, code=code)


def interval_of(start, end):
    """Return `(kind, start_min, end_min)` with end after start, or None.

    Clock values are `HH:MM`. An end at or before the start crosses
    midnight. ISO values use whole minutes and do not compare with clocks.
    """
    start_clock = _clock_minutes(start)
    end_clock = _clock_minutes(end)
    if start_clock is not None and end_clock is not None:
        end_min = end_clock
        if end_min <= start_clock:
            end_min += 24 * 60
        if end_min <= start_clock:
            return None
        return ("clock", start_clock, end_min)
    start_at = parse_iso8601(start) if isinstance(start, str) else None
    end_at = parse_iso8601(end) if isinstance(end, str) else None
    if start_at is None or end_at is None or end_at <= start_at:
        return None
    start_min = int(start_at.timestamp() // 60)
    end_min = int(end_at.timestamp() // 60)
    if end_min <= start_min:
        return None
    return ("iso", start_min, end_min)


def end_from_duration(start, duration_min):
    """Return the end clock or ISO instant `duration_min` after start."""
    if type(duration_min) is not int or duration_min < 1 or duration_min >= 24 * 60:
        return None
    start_clock = _clock_minutes(start)
    if start_clock is not None:
        return _format_clock(start_clock + duration_min)
    start_at = parse_iso8601(start) if isinstance(start, str) else None
    if start_at is None:
        return None
    end_at = start_at + timedelta(minutes=duration_min)
    text = end_at.isoformat()
    if isinstance(start, str) and start.endswith("Z") and text.endswith("+00:00"):
        return text[:-6] + "Z"
    return text


def _clock_minutes(value):
    if not isinstance(value, str):
        return None
    match = _CLOCK.match(value)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def _format_clock(minutes):
    minutes = minutes % (24 * 60)
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _point(value):
    clock = _clock_minutes(value)
    if clock is not None:
        return ("clock", clock)
    parsed = parse_iso8601(value) if isinstance(value, str) else None
    if parsed is None:
        return None
    return ("iso", int(parsed.timestamp() // 60))


def _same_kind(left, right):
    return left is not None and right is not None and left[0] == right[0]


def _overlaps(left, right):
    if not _same_kind(left, right):
        return None
    return left[1] < right[2] and right[1] < left[2]
