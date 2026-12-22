"""Day-change full-cast refresh (v1.80).

At the day seam — axis loaded, seam adoption stamped, verify clean,
before the first segment is generated — every character is refreshed
through one `day_refresh` record:

- an absolutes scan re-prices every never/ever-style claim about the
  character's own future conduct in the actor's current psych_state (and in
  the reflection being filed) against the evidence ledger: kept only
  with evidence, rewritten as a track-record statement, or dropped
  to undecided;
- a supporting character who interacted with the protagonist that
  day files a two-part reflection — where he fell short of full
  satisfaction (shortfall) and which of the actor's actions drew no
  consequences (no_consequence) — which the engine stores as a
  day_reflection record, superseding the previous one, so the next
  day's packages push it into the reflection_yesterday seat;
- layer characters also maintain their layers: people
  snapshots reviewed under the sedimentation rule (basis-cited),
  the feeling snapshot updated. Their active factors are NOT
  regenerated here — since v1.83 the factor queue rolls at segment
  close; the refresh only audits it.

A character with no refresh for the day's date keeps the first
segment of the day shut (day_refresh_missing, armed per
world.day_refresh_gate_from).
"""

from __future__ import annotations

import copy
import re
from datetime import date as _date, timedelta

from engine import config as config_mod
from engine.cockpit import (
    FEELING_TEXT_LIMIT,
    PEOPLE_SNAPSHOT_LIMIT,
    is_layers_cockpit,
    validate_stored_cockpit,
)
from engine import abc as abc_mod
from engine.errors import EngineError
from engine.records import get_record, latest_entry, load_index
from engine.schema import nonempty_text, require_list, require_object
from engine.settle import fact_acting_ids
from engine.store import read_json, read_json_optional

CODE = "invalid_day_refresh"
DISPOSITIONS = ("kept_with_evidence", "rewritten", "dropped_to_undecided")
ABSOLUTE_RE = re.compile(r"\bnever\b|\bforever\b|from now on|for good", re.I)
REFLECTION_KEYS = ("shortfall", "no_consequence")


def _sentences(text):
    if not isinstance(text, str):
        return []
    parts = re.split(r"[。；;\n]+", text)
    return [p.strip() for p in parts if p and p.strip()]


def absolute_claims(text):
    """Sentences carrying an absolute about the actor's own conduct."""
    return [s for s in _sentences(text) if ABSOLUTE_RE.search(s)]


def _covered(claim, scan):
    for entry in scan:
        text = entry.get("claim") or ""
        if claim and (claim in text or text in claim):
            return entry
    return None


def _parse_date(text):
    try:
        return _date.fromisoformat(str(text)[:10])
    except ValueError:
        raise EngineError(CODE, "bad date %s" % text)


def interacted_yesterday(paths, character_id, refresh_date):
    """True when yesterday's settled segments' facts cast this character."""
    target = (_parse_date(refresh_date) - timedelta(days=1)).isoformat()
    if not paths.archive.is_dir():
        return False
    for path in sorted(paths.archive.glob("segment_*.json")):
        if not path.is_file():
            continue
        arch = read_json_optional(path)
        if not isinstance(arch, dict):
            continue
        start = arch.get("start") or ""
        if str(start)[:10] != target:
            continue
        for fact in arch.get("facts") or []:
            if isinstance(fact, dict) and character_id in fact_acting_ids(fact):
                return True
    return False


def validate_day_refresh(paths, payload):
    """Validate one day_refresh payload against the dataset. Pure."""
    require_object(payload, "day_refresh", code=CODE)
    allowed = {
        "character",
        "date",
        "absolutes_scanned",
        "absolutes_scan",
        "psych_state_new",
        "reflection",
        "layers",
    }
    extra = [key for key in payload if key not in allowed]
    if extra:
        raise EngineError(CODE, "day_refresh extra keys: %s" % ", ".join(sorted(extra)))
    character_id = nonempty_text(payload.get("character"), "character", code=CODE)
    if not paths.character(character_id).is_file():
        raise EngineError(CODE, "no character file for %s" % character_id)
    date = nonempty_text(payload.get("date"), "date", code=CODE)
    day = read_json(paths.day)
    if day.get("date") != date:
        raise EngineError(
            CODE,
            "refresh date %s does not match day.json date %s" % (date, day.get("date")),
        )
    if payload.get("absolutes_scanned") is not True:
        raise EngineError(CODE, "absolutes_scanned must be true")
    scan = require_list(payload.get("absolutes_scan"), "absolutes_scan", code=CODE)
    for i, entry in enumerate(scan):
        what = "absolutes_scan[%s]" % i
        require_object(entry, what, code=CODE)
        nonempty_text(entry.get("claim"), "%s.claim" % what, code=CODE)
        if entry.get("disposition") not in DISPOSITIONS:
            raise EngineError(
                CODE,
                "%s.disposition must be one of %s" % (what, ", ".join(DISPOSITIONS)),
            )
        if entry["disposition"] == "kept_with_evidence":
            refs = require_list(
                entry.get("evidence_refs"), "%s.evidence_refs" % what, code=CODE
            )
            if not refs:
                raise EngineError(
                    CODE, "%s is kept_with_evidence but cites no evidence" % what
                )
        if entry["disposition"] == "rewritten":
            nonempty_text(entry.get("new_text"), "%s.new_text" % what, code=CODE)

    character = read_json(paths.character(character_id))
    psych_now = character.get("psych_state") or ""

    reflection = payload.get("reflection")
    reflection_texts = []
    if reflection is not None:
        require_object(reflection, "reflection", code=CODE)
        # v1.84: a filed reflection must carry its own gist — the
        # reflection_yesterday seat pushes gist + keys only, and a
        # gist silently derived from the first item's text is how
        # full prose used to leak into packages under a gist label.
        gist = reflection.get("gist")
        if not isinstance(gist, str) or not gist.strip():
            raise EngineError(
                CODE,
                "reflection.gist is required: the day_reflection record "
                "must carry an explicit gist (<= 80 chars)",
            )
        if len(gist) > 80:
            raise EngineError(
                CODE, "reflection.gist is %s chars; the limit is 80" % len(gist)
            )
        for key in REFLECTION_KEYS:
            rows = require_list(reflection.get(key), "reflection.%s" % key, code=CODE)
            for i, item in enumerate(rows):
                what = "reflection.%s[%s]" % (key, i)
                require_object(item, what, code=CODE)
                nonempty_text(item.get("text"), "%s.text" % what, code=CODE)
                nonempty_text(item.get("channel"), "%s.channel" % what, code=CODE)
                if key == "shortfall":
                    nonempty_text(
                        item.get("mechanism_family"),
                        "%s.mechanism_family" % what,
                        code=CODE,
                    )
                # v1.87: reflection items may carry an ABC coordinate
                # — no_consequence {a, b} authorizes that whole cell,
                # shortfall {a, b, c} names the unreached rung. When
                # filed it must exist in the table.
                coord = item.get("coordinate")
                if coord is not None:
                    table, _sha = abc_mod.load_table(paths.root)
                    if table is None:
                        raise EngineError(
                            CODE,
                            "%s.coordinate filed but the dataset has no "
                            "abc.json" % what,
                        )
                    abc_mod.validate_coordinate(
                        table,
                        coord,
                        "%s.coordinate" % what,
                        require_c=(key == "shortfall"),
                    )
                reflection_texts.append(item["text"])
    elif character_id not in config_mod.layer_characters(paths) and interacted_yesterday(
        paths, character_id, date
    ):
        # The two-part reflection is the supporting characters'
        # channel; layer carriers refresh through their layers.
        raise EngineError(
            "day_refresh_reflection_missing",
            "%s interacted with the protagonist on %s but filed no reflection"
            % (character_id, (_parse_date(date) - timedelta(days=1)).isoformat()),
        )

    # Every absolute claim in the standing psych_state and in the
    # reflection being filed must be adjudicated by the scan.
    for claim in absolute_claims(psych_now) + [
        c for t in reflection_texts for c in absolute_claims(t)
    ]:
        if _covered(claim, scan) is None:
            raise EngineError(
                CODE,
                "absolute claim not adjudicated in absolutes_scan: %s" % claim,
            )

    psych_new = payload.get("psych_state_new")
    if psych_new is not None:
        nonempty_text(psych_new, "psych_state_new", code=CODE)
        for claim in absolute_claims(psych_new):
            entry = _covered(claim, scan)
            if entry is None or entry["disposition"] != "kept_with_evidence":
                raise EngineError(
                    CODE,
                    "psych_state_new carries an absolute the scan did not "
                    "keep with evidence: %s" % claim,
                )
    for entry in scan:
        if entry["disposition"] in ("rewritten", "dropped_to_undecided"):
            claim = entry["claim"]
            if any(claim in s or s in claim for s in absolute_claims(psych_now)):
                if psych_new is None:
                    raise EngineError(
                        CODE,
                        "scan %ss a standing psych claim but psych_state_new "
                        "is not given: %s" % (entry["disposition"], claim),
                    )
                if any(claim in s or s in claim for s in absolute_claims(psych_new)):
                    raise EngineError(
                        CODE,
                        "psych_state_new still carries the %s claim: %s"
                        % (entry["disposition"], claim),
                    )
                if entry["disposition"] == "rewritten" and entry["new_text"] not in psych_new:
                    raise EngineError(
                        CODE,
                        "psych_state_new does not carry the rewritten text "
                        "for: %s" % claim,
                    )

    layers = payload.get("layers")
    if layers is not None:
        if character_id not in config_mod.layer_characters(paths):
            raise EngineError(
                CODE, "layers apply only to %s"
                % ", ".join(config_mod.layer_characters(paths))
            )
        require_object(layers, "layers", code=CODE)
        _validate_layers(paths, character_id, date, layers)
    return True


def _validate_layers(paths, character_id, date, layers):
    # v1.83: the factor queue rolls at segment close; a refresh that
    # still tries to submit active_factors is refused outright — the
    # refresh audits the queue, it never regenerates it.
    if "active_factors" in layers:
        raise EngineError(
            CODE,
            "layers.active_factors is no longer accepted: active factors "
            "roll at segment close (factor_update); the refresh only "
            "audits them",
        )
    updates = layers.get("people_updates")
    if updates is not None:
        require_object(updates, "layers.people_updates", code=CODE)
        for cid, value in updates.items():
            label = "layers.people_updates.%s" % cid
            if not isinstance(value, dict):
                raise EngineError(
                    "snapshot_basis_missing",
                    "%s must be {text, basis}; a bare text carries no basis"
                    % label,
                )
            text = value.get("text")
            if not isinstance(text, str) or not text.strip():
                raise EngineError(CODE, "%s.text is empty" % label)
            if len(text) > PEOPLE_SNAPSHOT_LIMIT:
                raise EngineError(
                    CODE,
                    "%s.text is %s chars; the snapshot limit is %s"
                    % (label, len(text), PEOPLE_SNAPSHOT_LIMIT),
                )
            basis = value.get("basis")
            if not isinstance(basis, list) or not basis:
                raise EngineError(
                    "snapshot_basis_missing",
                    "%s.basis is missing or empty" % label,
                )
            for rid in basis:
                record = get_record(paths, rid)
                if record is None:
                    raise EngineError(
                        "snapshot_basis_missing",
                        "%s cites unknown record %s" % (label, rid),
                    )
                if record.get("character") != character_id:
                    raise EngineError(
                        "snapshot_basis_missing",
                        "%s cites %s, a record of %s"
                        % (label, rid, record.get("character")),
                    )
    if layers.get("feeling") is not None:
        feeling = nonempty_text(layers.get("feeling"), "layers.feeling", code=CODE)
        if len(feeling) > FEELING_TEXT_LIMIT:
            raise EngineError(
                CODE,
                "layers.feeling is %s chars; the limit is %s"
                % (len(feeling), FEELING_TEXT_LIMIT),
            )


def plan_day_refresh(paths, payload):
    """Validate and build the writes for one day_refresh.

    Returns {character_id, character (updated file), reflection_record,
    supersede_ids, cockpit (updated record or None)}.
    """
    validate_day_refresh(paths, payload)
    character_id = payload["character"]
    date = payload["date"]
    character = read_json(paths.character(character_id))
    if payload.get("psych_state_new") is not None:
        character["psych_state"] = payload["psych_state_new"]
    character["refreshed_at"] = date

    reflection_record = None
    supersede_ids = []
    reflection = payload.get("reflection")
    if reflection is not None:
        items = []
        n = 0
        for key in REFLECTION_KEYS:
            for item in reflection.get(key) or []:
                n += 1
                row = {
                    "id": "R-%s-%s-S%s" % (character_id, date.replace("-", ""), n),
                    "kind": key,
                    "text": item["text"],
                    "channel": item["channel"],
                }
                if key == "shortfall":
                    row["mechanism_family"] = item["mechanism_family"]
                if isinstance(item.get("coordinate"), dict):
                    row["coordinate"] = dict(item["coordinate"])
                items.append(row)
        gist = reflection["gist"]
        reflection_record = {
            "character": character_id,
            "type": "day_reflection",
            "counterpart": (config_mod.protagonist_id(paths)
                        if character_id != config_mod.protagonist_id(paths)
                        else None),
            "date": date,
            "segment_id": None,
            "status": "active",
            "gist": gist,
            "text": "；".join(item["text"] for item in items) or gist,
            "items": items,
        }
        index = load_index(paths)
        if index is not None:
            for entry in index["records"]:
                if (
                    entry.get("character") == character_id
                    and entry.get("type") == "day_reflection"
                    and entry.get("status") == "active"
                ):
                    supersede_ids.append(entry["id"])

    cockpit = None
    layers = payload.get("layers")
    if layers is not None:
        path = paths.protagonist_compartment(character_id)
        previous = read_json(path) if path.is_file() else None
        if previous is None:
            cockpit = {
                "character_id": character_id,
                "active_factors": [],
                "longterm_memory": {"people": {}, "feeling": None},
            }
        else:
            validate_stored_cockpit(previous, character_id)
            cockpit = copy.deepcopy(previous)
        longterm = cockpit.setdefault("longterm_memory", {"people": {}, "feeling": None})
        people = dict(longterm.get("people") or {})
        for cid, value in (layers.get("people_updates") or {}).items():
            people[cid] = {
                "text": value["text"],
                "updated": date,
                "basis": list(value["basis"]),
            }
        longterm["people"] = people
        if layers.get("feeling") is not None:
            longterm["feeling"] = {"text": layers["feeling"], "updated": date}
        cockpit["longterm_memory"] = longterm
        validate_stored_cockpit(cockpit, character_id)
    return {
        "character_id": character_id,
        "date": date,
        "character": character,
        "reflection_record": reflection_record,
        "supersede_ids": supersede_ids,
        "cockpit": cockpit,
    }
